// PitCraft browser client: Three.js view of the mine, polling the Django sim.
//
// Coordinates: the simulation uses x = east, y = north, z = up (metres).
// Three.js is y-up, so we map (x, y, z) -> (X = x, Y = z - zRef, Z = -y).
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { CSS2DRenderer, CSS2DObject } from 'three/addons/renderers/CSS2DRenderer.js';
import { MarchingCubes } from 'three/addons/objects/MarchingCubes.js';
import {
  decodeFloat32,
  decodeUint8,
  angleLerp,
  fmt,
  clock,
  stateLabel,
  ptToSegmentDist,
  ptToPolylineDist,
} from './geometry_utils.js';

const $ = (id) => document.getElementById(id);
const POLL_MS = 100;
const IDLE_POLL_MS = 1000;

// ---------------------------------------------------------------- network
function csrf() {
  const m = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
  return m ? decodeURIComponent(m[1]) : '';
}
async function post(url, body) {
  let r;
  try {
    r = await fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf() },
      body: JSON.stringify(body),
    });
  } catch {
    throw new Error(`Unable to reach PitCraft server (${url}) — verify the server is running and reload.`);
  }
  if (!r.ok) {
    let detail = '';
    try {
      const txt = await r.text();
      try {
        const j = JSON.parse(txt);
        detail = j.error || j.reply || j.message || '';
      } catch {
        detail = txt && !txt.trim().startsWith('<') ? txt.trim().slice(0, 220) : '';
      }
    } catch {}
    const hint = r.status === 403
      ? 'Session/CSRF token expired — reload the browser page.'
      : (r.status >= 500
        ? 'Internal server error — check the PitCraft server log.'
        : 'Invalid request — check your inputs or restart PitCraft if updated.');
    throw new Error(detail ? `${detail} (${url})` : `${hint} (${url}, HTTP ${r.status})`);
  }
  return r.json();
}

// ---------------------------------------------------------------- scene
const view = $('view');
const renderer = new THREE.WebGLRenderer({ antialias: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.localClippingEnabled = true;
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.04;
renderer.outputColorSpace = THREE.SRGBColorSpace;
view.appendChild(renderer.domElement);

const labelRenderer = new CSS2DRenderer();
Object.assign(labelRenderer.domElement.style, { position: 'fixed', top: '0', left: '0', pointerEvents: 'none' });
view.appendChild(labelRenderer.domElement);

const scene = new THREE.Scene();
scene.background = new THREE.Color(0xc2d8ea);
scene.fog = new THREE.Fog(0xc6dbea, 950, 2600);

const camera = new THREE.PerspectiveCamera(50, 1, 1, 6000);
const controls = new OrbitControls(camera, renderer.domElement);
controls.maxPolarAngle = Math.PI / 2 - 0.03;
controls.enableDamping = true;
// Stage V63: Explicit mobile pinch-zoom + two-finger pan touch bindings
renderer.domElement.style.touchAction = 'none';
controls.touches = { ONE: THREE.TOUCH.ROTATE, TWO: THREE.TOUCH.DOLLY_PAN };

// Soft atmospheric sky dome gradient for museum-diorama depth
(function addSkyDome() {
  const c = document.createElement('canvas');
  c.width = 16; c.height = 256;
  const ctx = c.getContext('2d');
  const grad = ctx.createLinearGradient(0, 0, 0, 256);
  grad.addColorStop(0.0, '#4f86be');
  grad.addColorStop(0.38, '#87b8dd');
  grad.addColorStop(0.52, '#d5e6f2');
  grad.addColorStop(0.62, '#c5d6df');
  grad.addColorStop(1.0, '#7e8a94');
  ctx.fillStyle = grad;
  ctx.fillRect(0, 0, 16, 256);
  const skyTex = new THREE.CanvasTexture(c);
  skyTex.colorSpace = THREE.SRGBColorSpace;
  const sky = new THREE.Mesh(
    new THREE.SphereGeometry(2800, 24, 16),
    new THREE.MeshBasicMaterial({ map: skyTex, side: THREE.BackSide, fog: false, depthWrite: false })
  );
  sky.renderOrder = -10;
  scene.add(sky);
})();

scene.add(new THREE.HemisphereLight(0xeef6ff, 0x6f5e47, 0.95));
const sun = new THREE.DirectionalLight(0xfff5e4, 2.0);
sun.position.set(-180, 420, 220);
sun.castShadow = true;
sun.shadow.mapSize.set(1024, 1024);
sun.shadow.camera.near = 60;
sun.shadow.camera.far = 1400;
sun.shadow.camera.left = -360;
sun.shadow.camera.right = 360;
sun.shadow.camera.top = 340;
sun.shadow.camera.bottom = -340;
sun.shadow.bias = -0.0006;
sun.shadow.normalBias = 0.12;
scene.add(sun);
scene.add(sun.target);

const fillLight = new THREE.DirectionalLight(0xbcd9f7, 0.45);
fillLight.position.set(520, 220, -420);
scene.add(fillLight);

// Procedural PBR CanvasTextures (100% local, zero external network assets)
function makeDioramaTextures() {
  const maxAniso = Math.min(4, renderer.capabilities.getMaxAnisotropy());
  const mkCanvas = (w, h) => { const c = document.createElement('canvas'); c.width = w; c.height = h; return c; };

  // 1. Subtle granular earth/rock micro-texture (neutral white-grey so vertex colors shine cleanly)
  const tc = mkCanvas(256, 256);
  const tctx = tc.getContext('2d');
  tctx.fillStyle = '#efefef';
  tctx.fillRect(0, 0, 256, 256);
  let seed = 4242;
  const rnd = () => { seed = (seed * 1664525 + 1013904223) >>> 0; return seed / 4294967296; };
  for (let i = 0; i < 6500; i++) {
    const v = Math.floor(215 + rnd() * 40);
    tctx.fillStyle = `rgb(${v},${v},${v})`;
    tctx.fillRect(rnd() * 256, rnd() * 256, 1 + rnd() * 2.2, 1 + rnd() * 2.2);
  }
  const terrainTex = new THREE.CanvasTexture(tc);
  terrainTex.wrapS = terrainTex.wrapT = THREE.RepeatWrapping;
  terrainTex.colorSpace = THREE.SRGBColorSpace;
  terrainTex.anisotropy = maxAniso;

  // 2. Compacted gravel haul road texture with dual haul-truck wheel ruts & shoulders
  const rc = mkCanvas(256, 256);
  const rctx = rc.getContext('2d');
  rctx.fillStyle = '#736c62';
  rctx.fillRect(0, 0, 256, 256);
  // Subtle paler gravel shoulders along top/bottom (road edges in V)
  rctx.fillStyle = 'rgba(182, 170, 152, 0.34)';
  rctx.fillRect(0, 0, 256, 22);
  rctx.fillRect(0, 234, 256, 22);
  // Subtle darker dual wheel-track lanes
  rctx.fillStyle = 'rgba(42, 39, 36, 0.24)';
  rctx.fillRect(0, 56, 256, 36);
  rctx.fillRect(0, 164, 256, 36);
  // Faint compacted crown line down the middle
  rctx.fillStyle = 'rgba(220, 210, 192, 0.16)';
  rctx.fillRect(0, 124, 256, 8);
  for (let i = 0; i < 3800; i++) {
    const v = Math.floor(85 + rnd() * 65);
    rctx.fillStyle = `rgba(${v},${v - 3},${v - 8},0.28)`;
    rctx.fillRect(rnd() * 256, rnd() * 256, 1.5 + rnd() * 2.5, 1 + rnd() * 1.5);
  }
  const roadTex = new THREE.CanvasTexture(rc);
  roadTex.wrapS = roadTex.wrapT = THREE.RepeatWrapping;
  roadTex.colorSpace = THREE.SRGBColorSpace;
  roadTex.anisotropy = maxAniso;

  // 3. Corrugated industrial steel cladding texture for processing plant buildings
  const sc = mkCanvas(128, 128);
  const sctx = sc.getContext('2d');
  sctx.fillStyle = '#d4dde6';
  sctx.fillRect(0, 0, 128, 128);
  for (let x = 0; x < 128; x += 8) {
    sctx.fillStyle = 'rgba(255,255,255,0.22)';
    sctx.fillRect(x, 0, 3, 128);
    sctx.fillStyle = 'rgba(25,38,52,0.22)';
    sctx.fillRect(x + 4, 0, 3, 128);
  }
  // Horizontal girts / panel seams
  sctx.fillStyle = 'rgba(18,28,40,0.16)';
  sctx.fillRect(0, 42, 128, 2);
  sctx.fillRect(0, 86, 128, 2);
  const steelTex = new THREE.CanvasTexture(sc);
  steelTex.wrapS = steelTex.wrapT = THREE.RepeatWrapping;
  steelTex.repeat.set(3, 2);
  steelTex.colorSpace = THREE.SRGBColorSpace;
  steelTex.anisotropy = maxAniso;

  // 4. Museum geological strata cutaway texture for tabletop plinth walls
  const gc = mkCanvas(256, 128);
  const gctx = gc.getContext('2d');
  const ggrad = gctx.createLinearGradient(0, 0, 0, 128);
  ggrad.addColorStop(0.00, '#6e5235'); // topsoil / overburden
  ggrad.addColorStop(0.10, '#8f6b47'); // weathered saprolite
  ggrad.addColorStop(0.32, '#9e7d57'); // oxidized host rock
  ggrad.addColorStop(0.52, '#7b7265'); // transition zone
  ggrad.addColorStop(0.76, '#565960'); // fresh sulfide bedrock
  ggrad.addColorStop(1.00, '#3e4249'); // deep basement
  gctx.fillStyle = ggrad;
  gctx.fillRect(0, 0, 256, 128);
  // Subtle sedimentary / metamorphic bedding lines
  for (let y = 6; y < 126; y += 5) {
    const a = 0.05 + rnd() * 0.09;
    gctx.fillStyle = rnd() > 0.5 ? `rgba(255,245,230,${a.toFixed(2)})` : `rgba(20,22,26,${a.toFixed(2)})`;
    gctx.fillRect(0, y, 256, 1 + rnd() * 2);
  }
  const strataTex = new THREE.CanvasTexture(gc);
  strataTex.wrapS = THREE.RepeatWrapping;
  strataTex.wrapT = THREE.ClampToEdgeWrapping;
  strataTex.colorSpace = THREE.SRGBColorSpace;
  strataTex.anisotropy = maxAniso;

  // 5. Tileable procedural water-ripple texture (scrolled via UV offset in animate() — zero extra draw calls!)
  const wc = mkCanvas(128, 128);
  const wctx = wc.getContext('2d');
  wctx.fillStyle = '#d8f0ff';
  wctx.fillRect(0, 0, 128, 128);
  for (let i = 0; i < 42; i++) {
    const rx = rnd() * 128, ry = rnd() * 128;
    const rw = 14 + rnd() * 28, rh = 3 + rnd() * 5;
    wctx.fillStyle = rnd() > 0.45 ? 'rgba(255,255,255,0.22)' : 'rgba(14,85,135,0.16)';
    wctx.beginPath();
    wctx.ellipse(rx, ry, rw, rh, 0.15, 0, Math.PI * 2);
    wctx.fill();
  }
  const waterTex = new THREE.CanvasTexture(wc);
  waterTex.wrapS = waterTex.wrapT = THREE.RepeatWrapping;
  waterTex.repeat.set(4, 4);
  waterTex.colorSpace = THREE.SRGBColorSpace;
  waterTex.anisotropy = maxAniso;

  return { terrain: terrainTex, road: roadTex, steel: steelTex, strata: strataTex, water: waterTex };
}
const TEX = makeDioramaTextures();

function setShadows(obj, cast = true, receive = true) {
  obj.traverse((o) => {
    if (o.isMesh) {
      o.castShadow = cast;
      o.receiveShadow = receive;
    }
  });
  return obj;
}

function resize() {
  const w = window.innerWidth, h = window.innerHeight;
  renderer.setSize(w, h);
  labelRenderer.setSize(w, h);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  if (w <= 700) {
    setPanelCollapsed?.($('toolbar'), true);
    setPanelCollapsed?.($('stats'), true);
  }
}
window.addEventListener('resize', resize);
resize();

// ---------------------------------------------------------------- state
const S = {
  scenario: null, zRef: 0, zMaxOrig: 0, nx: 0, ny: 0, cell: 1,
  heights: null, original: null, blasted: null, noise: null,
  terrain: null, dioramaPlinth: null, layout: null, layoutKey: '', lastLayout: null,
  drillholesGroup: null, drillholesKey: '', showDrillholes: true,
  orePadRects: [], pafPadRects: [], topsoilPadRects: [], tsfRects: [],
  deposit: 'gold', gradeUnit: 'g/t', defaultRoute: 'cil', cutoffGrade: 0.8,
  clicksGroup: null, clicksKey: '',
  pendingGroup: null, pendingKey: '',
  blastEffects: [], lastBlastSeq: 0, lastBlastPattern: null,
  tool: 'orbit', dragStart: null, dragGroup: null,
  roadDraft: [], roadGroup: null, hoverPt: null,
  trucks: new Map(), excavator: null, excavators: new Map(),
  topsoilDozers: new Map(), topsoilLoader: null, topsoilTrucks: new Map(), topsoilWindrow: null, wasTopsoilStripping: false, topsoilOpsActive: false,
  conveyorBelts: [], dumpRamps: [], pitWallRamps: new Map(), dozers: [], loaders: [],
  plantAgitators: [], plantVapors: [], tsfSpigots: [], tsfPonds: [],
  flowPulses: [], pumpBeacons: [], constructionRigs: [],
  waterTruck: null, drillRig: null, animClock: 0, seqAutoCollapsed: false,
  dozerPhases: new Map(), loaderPhases: new Map(),
  pitLakeGroup: null, networkHighlightGroup: null, lastStats: null, lastWaterNetwork: null, lastReadiness: null, pinnedInspect: null,
  simTime: 0, passTime: 30, running: false, assigned: false,
  sub: {
    open: false,
    source: 'drilled',
    minHoles: 4,
    mode: 'shell_blocks',
    colorBy: 'grade',
    cutoff: null,
    groundOpacity: 0.30,
    wireframe: false,
    sliceX: 500,
    sliceY: 400,
    sliceZ: 0,
    showTraces: true,
    includeMined: false,
    data: null,
    group: null,
    planes: [
      new THREE.Plane(new THREE.Vector3(-1, 0, 0), 500),
      new THREE.Plane(new THREE.Vector3(0, 0, 1), 400),
      new THREE.Plane(new THREE.Vector3(0, -1, 0), 100),
    ],
    fetching: false,
    lastDrillCount: -1,
    lastPitRemoved: -1,
  },
  coreLogOpen: false,
  selectedHoleId: null,
  coreLogCount: -1,
};
const toV = (x, y, z) => new THREE.Vector3(x, z - S.zRef, -y);

function heightAt(x, y) {
  const i = Math.min(Math.max(Math.floor(x / S.cell), 0), S.nx - 1);
  const j = Math.min(Math.max(Math.floor(y / S.cell), 0), S.ny - 1);
  return S.heights[j * S.nx + i];
}

// ---------------------------------------------------------------- terrain
const GROUND = [0.47, 0.55, 0.31], GROUND_HIGH = [0.60, 0.58, 0.38];
const SUBSOIL = [0.60, 0.43, 0.27];
const ROCK_TOP = [0.66, 0.55, 0.42], ROCK_DEEP = [0.40, 0.38, 0.37];
const BLASTED = [0.84, 0.62, 0.36];
const WASTE = [0.58, 0.52, 0.46];
const ORE_PILE = [0.78, 0.65, 0.28];
const PAF_PILE = [0.46, 0.36, 0.52];
const TOPSOIL_PILE = [0.30, 0.23, 0.15];
const TAILINGS = [0.73, 0.71, 0.65];

function isInRects(k, rects) {
  if (!rects.length) return false;
  const i = k % S.nx;
  const j = Math.floor(k / S.nx);
  const cx = (i + 0.5) * S.cell;
  const cy = (j + 0.5) * S.cell;
  for (const [x, y, w, l] of rects) {
    if (cx >= x && cx <= x + w && cy >= y && cy <= y + l) return true;
  }
  return false;
}

function terrainSlopeAt(k) {
  const h = S.heights;
  const nx = S.nx;
  const ny = S.ny;
  if (!h || nx < 2 || ny < 2) return 0;
  const i = k % nx;
  const j = (k - i) / nx;
  const hL = i > 0 ? h[k - 1] : h[k];
  const hR = i < nx - 1 ? h[k + 1] : h[k];
  const hD = j > 0 ? h[k - nx] : h[k];
  const hU = j < ny - 1 ? h[k + nx] : h[k];
  const dxSpan = (i > 0 && i < nx - 1) ? (2.0 * S.cell) : S.cell;
  const dySpan = (j > 0 && j < ny - 1) ? (2.0 * S.cell) : S.cell;
  return Math.hypot((hR - hL) / dxSpan, (hU - hD) / dySpan);
}

function colourVertex(k, colours) {
  const isBlasted = Boolean(S.blasted && S.blasted[k]);
  let c;
  if (isBlasted) {
    c = BLASTED;
  } else {
    const dz = S.heights[k] - S.original[k];
    if (dz < -0.05) {
      if (dz > -0.75) {
        c = SUBSOIL;
      } else {
        const depth = -dz;
        const slope = terrainSlopeAt(k);
        const f = Math.min((depth - 0.75) / 29, 1);
        const benchIdx = Math.floor((depth + 0.25) / 5.0);
        const strataTone = (benchIdx % 2 === 0) ? 1.0 : 0.90;
        if (slope >= 0.55) {
          // Steep cut bench batter face: darker exposed stratified rock wall
          const wallFade = Math.min(1.0, (slope - 0.55) / 1.4);
          const shade = (0.76 - 0.14 * wallFade) * strataTone;
          c = [
            (ROCK_TOP[0] + (ROCK_DEEP[0] - ROCK_TOP[0]) * f) * shade * 1.03,
            (ROCK_TOP[1] + (ROCK_DEEP[1] - ROCK_TOP[1]) * f) * shade * 0.96,
            (ROCK_TOP[2] + (ROCK_DEEP[2] - ROCK_TOP[2]) * f) * shade * 0.90,
          ];
        } else {
          // Flat catch berm / working bench floor: lighter compacted dusty terrace
          const liftLight = 1.12 * (0.96 + 0.04 * (benchIdx % 2));
          c = [
            (ROCK_TOP[0] + (ROCK_DEEP[0] - ROCK_TOP[0]) * f) * liftLight,
            (ROCK_TOP[1] + (ROCK_DEEP[1] - ROCK_TOP[1]) * f) * liftLight,
            (ROCK_TOP[2] + (ROCK_DEEP[2] - ROCK_TOP[2]) * f) * liftLight * 0.98,
          ];
        }
      }
    } else if (dz > 0.05) {
      const slope = terrainSlopeAt(k);
      const isTsf = isInRects(k, S.tsfRects);
      const isOre = isInRects(k, S.orePadRects);
      const isPaf = isInRects(k, S.pafPadRects);
      const isTopsoil = isInRects(k, S.topsoilPadRects);
      const base = isOre
        ? ORE_PILE
        : (isPaf
          ? PAF_PILE
          : (isTopsoil
            ? TOPSOIL_PILE
            : (isTsf ? TAILINGS : WASTE)));
      const liftStep = Math.floor(dz / 6.0);
      const liftTint = Math.min(liftStep * 0.035, 0.14);
      if (!isTsf && !isTopsoil && slope >= 0.42) {
        // Steep 37-deg dump/stockpile repose batter face: darker rilled rock talus
        const talusShade = 0.78 - Math.min(0.10, (slope - 0.42) * 0.12);
        c = base.map((v) => (v + liftTint * 0.4) * talusShade);
      } else if (!isTsf && !isTopsoil) {
        // Flat compacted lift top & inter-lift catch berm terrace: crisp light deck
        c = base.map((v) => (v + liftTint) * 1.10);
      } else {
        const f = Math.min(dz / 20, 1) * 0.12;
        c = base.map((v) => v + f);
      }
    } else {
      const span = S.zMaxOrig - S.zRef;
      if (span > 1.0) {
        const ef = Math.min(Math.max((S.original[k] - S.zRef) / span, 0), 1);
        c = [0, 1, 2].map((n) => GROUND[n] + (GROUND_HIGH[n] - GROUND[n]) * ef);
      } else {
        c = GROUND;
      }
    }
  }
  const n = isBlasted ? (0.85 + 0.30 * S.noise[k]) : (0.92 + 0.16 * S.noise[k]);
  colours[3 * k] = Math.min(1, c[0] * n);
  colours[3 * k + 1] = Math.min(1, c[1] * n);
  colours[3 * k + 2] = Math.min(1, c[2] * n);
}

function buildTerrain(t) {
  if (S.terrain) { scene.remove(S.terrain); S.terrain.geometry.dispose(); }
  Object.assign(S, { nx: t.nx, ny: t.ny, cell: t.cell, zRef: t.z_ref });
  S.heights = decodeFloat32(t.heights_b64);
  const n = S.nx * S.ny;
  S.original = t.original_b64 ? decodeFloat32(t.original_b64) : new Float32Array(n).fill(S.zRef);
  let zMax = S.zRef;
  for (let k = 0; k < n; k++) {
    if (S.original[k] > zMax) zMax = S.original[k];
  }
  S.zMaxOrig = zMax;
  const selTerrain = $('sel-terrain');
  if (selTerrain) {
    const dp = String(t.dem_path || '');
    if (dp === 'sample') selTerrain.value = 'sample';
    else if (!dp) selTerrain.value = 'flat';
  }
  S.blasted = new Uint8Array(n);
  if (Array.isArray(t.blasted)) {
    for (const k of t.blasted) {
      if (k >= 0 && k < n) S.blasted[k] = 1;
    }
  }
  S.noise = new Float32Array(n);
  let seed = 12345;
  for (let k = 0; k < n; k++) { seed = (seed * 1664525 + 1013904223) >>> 0; S.noise[k] = seed / 4294967296; }

  const pos = new Float32Array(n * 3);
  const col = new Float32Array(n * 3);
  const uv = new Float32Array(n * 2);
  for (let j = 0; j < S.ny; j++) {
    for (let i = 0; i < S.nx; i++) {
      const k = j * S.nx + i;
      pos[3 * k] = (i + 0.5) * S.cell;
      pos[3 * k + 1] = S.heights[k] - S.zRef;
      pos[3 * k + 2] = -(j + 0.5) * S.cell;
      uv[2 * k] = (i * S.cell) / 22.0;
      uv[2 * k + 1] = (j * S.cell) / 22.0;
      colourVertex(k, col);
    }
  }
  const idx = new Uint32Array((S.nx - 1) * (S.ny - 1) * 6);
  let p = 0;
  for (let j = 0; j < S.ny - 1; j++) {
    for (let i = 0; i < S.nx - 1; i++) {
      const a = j * S.nx + i, b = a + 1, c = a + S.nx, d = c + 1;
      idx[p++] = a; idx[p++] = b; idx[p++] = c;
      idx[p++] = b; idx[p++] = d; idx[p++] = c;
    }
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  geo.setAttribute('uv', new THREE.BufferAttribute(uv, 2));
  geo.setAttribute('color', new THREE.BufferAttribute(col, 3));
  geo.setIndex(new THREE.BufferAttribute(idx, 1));
  geo.computeVertexNormals();
  S.terrain = new THREE.Mesh(
    geo,
    new THREE.MeshStandardMaterial({
      vertexColors: true,
      map: TEX.terrain,
      roughness: 0.93,
      metalness: 0.02,
    })
  );
  // Terrain receives shadows from equipment/plants/dams without wasting 400k self-shadow triangles on laptop GPUs
  S.terrain.receiveShadow = true;
  S.terrain.castShadow = false;
  scene.add(S.terrain);

  // Center directional shadow frustum cleanly on the tabletop terrain
  const wM = S.nx * S.cell;
  const lM = S.ny * S.cell;
  const cx = wM * 0.5, cz = -lM * 0.5;
  sun.target.position.set(cx, 0, cz);
  sun.position.set(cx - 280, 410, cz + 250);
  const halfSpan = Math.max(wM, lM) * 0.65;
  sun.shadow.camera.left = -halfSpan;
  sun.shadow.camera.right = halfSpan;
  sun.shadow.camera.top = halfSpan;
  sun.shadow.camera.bottom = -halfSpan;
  sun.shadow.camera.updateProjectionMatrix();

  buildDioramaPlinth();
  applyTerrainSubsurfaceStyle();
}

function buildDioramaPlinth() {
  if (S.dioramaPlinth) {
    removeGroup(S.dioramaPlinth);
    S.dioramaPlinth = null;
  }
  if (!S.heights || S.nx < 2 || S.ny < 2) return;
  const g = new THREE.Group();
  const yBase = -36.0;
  const strataMat = new THREE.MeshStandardMaterial({
    map: TEX.strata,
    roughness: 0.94,
    metalness: 0.04,
    side: THREE.DoubleSide,
  });

  function addSideWall(samples, repeatU) {
    const count = samples.length;
    const pos = new Float32Array(count * 2 * 3);
    const uv = new Float32Array(count * 2 * 2);
    const idx = new Uint32Array((count - 1) * 6);
    for (let s = 0; s < count; s++) {
      const [x, y, zTop] = samples[s];
      const u = (s / (count - 1)) * repeatU;
      const top = toV(x, y, zTop);
      const bot = new THREE.Vector3(top.x, yBase, top.z);
      const v0 = s * 2;
      pos[3 * v0] = top.x; pos[3 * v0 + 1] = top.y; pos[3 * v0 + 2] = top.z;
      pos[3 * (v0 + 1)] = bot.x; pos[3 * (v0 + 1) + 1] = bot.y; pos[3 * (v0 + 1) + 2] = bot.z;
      uv[2 * v0] = u; uv[2 * v0 + 1] = 1.0;
      uv[2 * (v0 + 1)] = u; uv[2 * (v0 + 1) + 1] = 0.0;
    }
    let p = 0;
    for (let s = 0; s < count - 1; s++) {
      const a = s * 2, b = a + 1, c = a + 2, d = a + 3;
      idx[p++] = a; idx[p++] = b; idx[p++] = c;
      idx[p++] = b; idx[p++] = d; idx[p++] = c;
    }
    const geo = new THREE.BufferGeometry();
    geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    geo.setAttribute('uv', new THREE.BufferAttribute(uv, 2));
    geo.setIndex(new THREE.BufferAttribute(idx, 1));
    geo.computeVertexNormals();
    const m = new THREE.Mesh(geo, strataMat);
    m.receiveShadow = true;
    g.add(m);
  }

  const x0 = 0.5 * S.cell, x1 = (S.nx - 0.5) * S.cell;
  const y0 = 0.5 * S.cell, y1 = (S.ny - 0.5) * S.cell;
  const stepX = Math.max(1, Math.floor(S.nx / 120));
  const stepY = Math.max(1, Math.floor(S.ny / 120));

  const south = [], north = [], west = [], east = [];
  for (let i = 0; i < S.nx; i += stepX) {
    south.push([(i + 0.5) * S.cell, y0, S.heights[i]]);
    north.push([(i + 0.5) * S.cell, y1, S.heights[(S.ny - 1) * S.nx + i]]);
  }
  if ((S.nx - 1) % stepX !== 0) {
    south.push([x1, y0, S.heights[S.nx - 1]]);
    north.push([x1, y1, S.heights[(S.ny - 1) * S.nx + (S.nx - 1)]]);
  }
  for (let j = 0; j < S.ny; j += stepY) {
    west.push([x0, (j + 0.5) * S.cell, S.heights[j * S.nx]]);
    east.push([x1, (j + 0.5) * S.cell, S.heights[j * S.nx + (S.nx - 1)]]);
  }
  if ((S.ny - 1) % stepY !== 0) {
    west.push([x0, y1, S.heights[(S.ny - 1) * S.nx]]);
    east.push([x1, y1, S.heights[(S.ny - 1) * S.nx + (S.nx - 1)]]);
  }
  addSideWall(south, Math.max(2, (x1 - x0) / 80));
  addSideWall(north.reverse(), Math.max(2, (x1 - x0) / 80));
  addSideWall(west.reverse(), Math.max(2, (y1 - y0) / 80));
  addSideWall(east, Math.max(2, (y1 - y0) / 80));

  // Sleek dark architectural museum tabletop base plinth beneath geological block
  const baseMat = new THREE.MeshStandardMaterial({ color: 0x1e242c, roughness: 0.65, metalness: 0.18 });
  const trimMat = new THREE.MeshStandardMaterial({ color: 0x3b3026, roughness: 0.55, metalness: 0.12 });
  const spanW = x1 - x0;
  const spanL = y1 - y0;
  const plinthBox = new THREE.Mesh(new THREE.BoxGeometry(spanW + 8, 5.5, spanL + 8), baseMat);
  plinthBox.position.set((x0 + x1) * 0.5, yBase - 2.75, -(y0 + y1) * 0.5);
  g.add(plinthBox);
  const trimBand = new THREE.Mesh(new THREE.BoxGeometry(spanW + 10, 1.4, spanL + 10), trimMat);
  trimBand.position.set((x0 + x1) * 0.5, yBase - 0.5, -(y0 + y1) * 0.5);
  g.add(trimBand);

  scene.add(g);
  S.dioramaPlinth = g;
}

function _setAttrPartialUpdate(attr, minK, maxK, totalVerts) {
  if (!attr) return;
  if (typeof attr.clearUpdateRanges === 'function' && typeof attr.addUpdateRange === 'function') {
    attr.clearUpdateRanges();
    if (minK <= maxK && (maxK - minK + 1) < totalVerts * 0.4) {
      attr.addUpdateRange(minK * 3, (maxK - minK + 1) * 3);
    }
  }
  attr.needsUpdate = true;
}

function updateLocalTerrainNormals(geo, idx) {
  const normAttr = geo.attributes.normal;
  if (!normAttr || !S.heights) {
    geo.computeVertexNormals();
    return { minK: 0, maxK: S.nx * S.ny - 1 };
  }
  const nArr = normAttr.array;
  const h = S.heights;
  const nx = S.nx;
  const ny = S.ny;
  const inv2Cell = 0.5 / S.cell;
  const nCells = nx * ny;
  let minK = nCells;
  let maxK = -1;
  const touched = new Set();
  for (let n = 0; n < idx.length; n++) {
    const k = idx[n];
    if (k < 0 || k >= nCells) continue;
    const i = k % nx;
    const j = (k - i) / nx;
    touched.add(k);
    if (i > 0) touched.add(k - 1);
    if (i < nx - 1) touched.add(k + 1);
    if (j > 0) touched.add(k - nx);
    if (j < ny - 1) touched.add(k + nx);
  }
  for (const k of touched) {
    const i = k % nx;
    const j = (k - i) / nx;
    const hL = i > 0 ? h[k - 1] : h[k];
    const hR = i < nx - 1 ? h[k + 1] : h[k];
    const hD = j > 0 ? h[k - nx] : h[k];
    const hU = j < ny - 1 ? h[k + nx] : h[k];
    const dxSpan = (i > 0 && i < nx - 1) ? inv2Cell : (1.0 / S.cell);
    const dySpan = (j > 0 && j < ny - 1) ? inv2Cell : (1.0 / S.cell);
    const dzdx = (hR - hL) * dxSpan;
    const dzdy = (hU - hD) * dySpan;
    const nxv = -dzdx;
    const nyv = 1.0;
    const nzv = dzdy;
    const invLen = 1.0 / Math.hypot(nxv, nyv, nzv);
    const o = 3 * k;
    nArr[o] = nxv * invLen;
    nArr[o + 1] = nyv * invLen;
    nArr[o + 2] = nzv * invLen;
    if (k < minK) minK = k;
    if (k > maxK) maxK = k;
  }
  return { minK, maxK };
}

function applyTerrainDiff(diff, blastPattern = null) {
  if (!diff || !S.terrain) return;
  const idx = diff.idx || [];
  const blasted = diff.blasted || [];
  const unblasted = diff.unblasted || [];
  if (!idx.length && !blasted.length && !unblasted.length) return;
  const geo = S.terrain.geometry;
  const pos = geo.attributes.position.array;
  const col = geo.attributes.color.array;
  const nCells = S.nx * S.ny;
  let minPos = nCells, maxPos = -1;
  let minCol = nCells, maxCol = -1;
  for (const k of blasted) {
    if (k >= 0 && k < nCells) S.blasted[k] = 1;
  }
  for (const k of unblasted) {
    if (k >= 0 && k < nCells) S.blasted[k] = 0;
  }
  for (let n = 0; n < idx.length; n++) {
    const k = idx[n];
    S.heights[k] = diff.z[n];
    pos[3 * k + 1] = diff.z[n] - S.zRef;
    if (k < minPos) minPos = k;
    if (k > maxPos) maxPos = k;
  }
  // Re-colour updated cells plus their 4-connected neighbours so batter/berm slope shading stays crisp
  if (idx.length) {
    const colTouched = new Set();
    for (let n = 0; n < idx.length; n++) {
      const k = idx[n];
      if (k < 0 || k >= nCells) continue;
      const i = k % S.nx;
      const j = (k - i) / S.nx;
      colTouched.add(k);
      if (i > 0) colTouched.add(k - 1);
      if (i < S.nx - 1) colTouched.add(k + 1);
      if (j > 0) colTouched.add(k - S.nx);
      if (j < S.ny - 1) colTouched.add(k + S.nx);
    }
    for (const k of colTouched) {
      colourVertex(k, col);
      if (k < minCol) minCol = k;
      if (k > maxCol) maxCol = k;
    }
  }
  for (const k of blasted) {
    if (k >= 0 && k < nCells) {
      colourVertex(k, col);
      if (k < minCol) minCol = k;
      if (k > maxCol) maxCol = k;
    }
  }
  for (const k of unblasted) {
    if (k >= 0 && k < nCells) {
      colourVertex(k, col);
      if (k < minCol) minCol = k;
      if (k > maxCol) maxCol = k;
    }
  }
  if (idx.length) {
    _setAttrPartialUpdate(geo.attributes.position, minPos, maxPos, nCells);
    if (idx.length > nCells * 0.25) {
      geo.computeVertexNormals();
    } else {
      const { minK, maxK } = updateLocalTerrainNormals(geo, idx);
      _setAttrPartialUpdate(geo.attributes.normal, minK, maxK, nCells);
    }
  }
  _setAttrPartialUpdate(geo.attributes.color, minCol, maxCol, nCells);
  clampAllEquipmentAboveGround();
  const pat = blastPattern || S.lastBlastPattern;
  const newSeq = pat && Number(pat.seq || 0) > (S.lastBlastSeq || 0);
  if (newSeq) {
    S.lastBlastSeq = Number(pat.seq);
    S.lastBlastPattern = pat;
  }
  if ((blasted.length || newSeq) && (S.lastSimDt || 0) <= 600) {
    triggerBlastPlume(blasted, newSeq ? pat : null);
  }
}

function clampAllEquipmentAboveGround() {
  if (!S.heights) return;
  for (const ex of S.excavators.values()) clampAboveGround(ex.obj.position, 0.22);
  for (const tr of S.trucks.values()) clampAboveGround(tr.obj.position, 0.22);
  for (const dz of S.topsoilDozers.values()) clampAboveGround(dz.obj.position, 0.16);
  if (S.topsoilLoader) clampAboveGround(S.topsoilLoader.obj.position, 0.16);
  for (const tr of S.topsoilTrucks.values()) clampAboveGround(tr.obj.position, 0.22);
}

// ---------------------------------------------------------------- blast VFX (V76 millisecond wave)
function triggerBlastPlume(cellIndices, blastPattern = null) {
  if ((!cellIndices || !cellIndices.length) && !(blastPattern?.holes?.length)) return;
  if (!S.heights) return;
  // Compute centroid, ground elevation, and horizontal spread of newly blasted cells.
  let sumX = 0, sumY = 0, sumZ = 0;
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  const nCells = S.nx * S.ny;
  let count = 0;
  for (const k of (cellIndices || [])) {
    if (k < 0 || k >= nCells) continue;
    const i = k % S.nx;
    const j = Math.floor(k / S.nx);
    const x = (i + 0.5) * S.cell;
    const y = (j + 0.5) * S.cell;
    sumX += x; sumY += y; sumZ += S.heights[k];
    if (x < minX) minX = x; if (x > maxX) maxX = x;
    if (y < minY) minY = y; if (y > maxY) maxY = y;
    count++;
  }
  const rawHoles = Array.isArray(blastPattern?.holes) ? blastPattern.holes : [];
  if (!count && rawHoles.length) {
    for (const h of rawHoles) {
      sumX += h.x; sumY += h.y; sumZ += h.z;
      if (h.x < minX) minX = h.x; if (h.x > maxX) maxX = h.x;
      if (h.y < minY) minY = h.y; if (h.y > maxY) maxY = h.y;
      count++;
    }
  }
  if (!count) return;
  const cx = sumX / count, cy = sumY / count, cz = sumZ / count;
  const span = Math.max(12, Math.min(80, Math.hypot(maxX - minX, maxY - minY) * 0.55));

  // Cap concurrent plumes to 1 so fast-forwarding never stacks opaque walls over the pit.
  while (S.blastEffects.length >= 1) {
    const old = S.blastEffects.shift();
    removeGroup(old.group);
  }

  // Clear drilled collar cones once the shot detonates
  if (S.drillRig?.collarCones) {
    for (const c of S.drillRig.collarCones) c.visible = false;
  }

  const group = new THREE.Group();
  const basePos = toV(cx, cy, cz);

  // 1. Millisecond sequential echelon hole detonation wave (V76)
  const waveHoles = [];
  const maxDelayMs = Math.max(25, Number(blastPattern?.duration_ms || 0), rawHoles.reduce((m, h) => Math.max(m, Number(h.delay_ms || 0)), 0));
  const waveWindowSec = 0.85;
  const sparkGeo = new THREE.SphereGeometry(0.95, 8, 6);
  const jetGeo = new THREE.ConeGeometry(0.65, 3.6, 8);
  const holeSource = rawHoles.length
    ? rawHoles
    : Array.from({ length: 9 }, (_, idx) => {
        const r = Math.floor(idx / 3), c = idx % 3;
        const hx = minX + ((r + 0.5) / 3) * Math.max(6, maxX - minX);
        const hy = minY + ((c + 0.5) / 3) * Math.max(6, maxY - minY);
        return { x: hx, y: hy, z: heightAt(hx, hy), delay_ms: r * 25 + c * 8 };
      });
  for (const h of holeSource.slice(0, 28)) {
    const pos = toV(h.x, h.y, h.z);
    const fireAt = (Number(h.delay_ms || 0) / maxDelayMs) * waveWindowSec;
    const sparkMat = new THREE.MeshBasicMaterial({
      color: 0xffd27a, transparent: true, opacity: 0.0, depthWrite: false,
    });
    const spark = new THREE.Mesh(sparkGeo, sparkMat);
    spark.position.set(pos.x, pos.y + 0.7, pos.z);
    spark.visible = false;
    group.add(spark);

    const jetMat = new THREE.MeshBasicMaterial({
      color: 0xe6a85c, transparent: true, opacity: 0.0, depthWrite: false,
    });
    const jet = new THREE.Mesh(jetGeo, jetMat);
    jet.position.set(pos.x, pos.y + 1.8, pos.z);
    jet.visible = false;
    group.add(jet);

    waveHoles.push({ spark, sparkMat, jet, jetMat, baseY: pos.y, fireAt });
  }

  // 2. Brief subterranean flash disc at the blast bench
  const flashMat = new THREE.MeshBasicMaterial({
    color: 0xffb347, transparent: true, opacity: 0.72, side: THREE.DoubleSide, depthWrite: false,
  });
  const flash = new THREE.Mesh(new THREE.CircleGeometry(span * 0.40, 20), flashMat);
  flash.rotation.x = -Math.PI / 2;
  flash.position.set(basePos.x, basePos.y + 0.8, basePos.z);
  group.add(flash);

  // 3. Expanding ground dust shockwave ring
  const ringMat = new THREE.MeshBasicMaterial({
    color: 0xe2b478, transparent: true, opacity: 0.56, side: THREE.DoubleSide, depthWrite: false,
  });
  const ring = new THREE.Mesh(new THREE.RingGeometry(span * 0.22, span * 0.36, 24), ringMat);
  ring.rotation.x = -Math.PI / 2;
  ring.position.set(basePos.x, basePos.y + 0.9, basePos.z);
  group.add(ring);

  // 4. Light, fast-dissipating translucent mineral dust puffs (low overdraw, never obscures pit for long)
  const puffPalette = [0xd6b07c, 0xc49d68, 0xb89a74, 0xa89279, 0x948370];
  const puffGeo = new THREE.SphereGeometry(1, 12, 10);
  const particles = [];
  const puffCount = Math.min(15, Math.max(9, Math.round(span * 0.28)));
  for (let p = 0; p < puffCount; p++) {
    const mat = new THREE.MeshLambertMaterial({
      color: puffPalette[p % puffPalette.length],
      transparent: true,
      opacity: 0.26,
      depthWrite: false,
    });
    const mesh = new THREE.Mesh(puffGeo, mat);
    const angle = Math.random() * Math.PI * 2;
    const dist = Math.sqrt(Math.random()) * span * 0.38;
    const ox = Math.cos(angle) * dist;
    const oz = Math.sin(angle) * dist;
    const r0 = 0.7 + Math.random() * 0.9;
    mesh.position.set(basePos.x + ox, basePos.y + 0.5 + Math.random() * 1.0, basePos.z + oz);
    mesh.scale.setScalar(r0);
    group.add(mesh);
    particles.push({
      mesh,
      mat,
      vx: Math.cos(angle) * (2.0 + Math.random() * 3.8) + (Math.random() - 0.5) * 1.4,
      vy: 9.0 + Math.random() * 10.0,
      vz: Math.sin(angle) * (2.0 + Math.random() * 3.8) + (Math.random() - 0.5) * 1.4,
      r0,
      grow: 0.55 + Math.random() * 0.65,
      life: 1.35 + Math.random() * 0.65,
    });
  }

  scene.add(group);
  S.blastEffects.push({ group, flash, flashMat, ring, ringMat, particles, waveHoles, age: 0, maxAge: 2.4 });
}

function updateBlastEffects(dt) {
  for (let i = S.blastEffects.length - 1; i >= 0; i--) {
    const fx = S.blastEffects[i];
    fx.age += dt;
    const t = fx.age;

    // Millisecond sequential hole initiation flashes + stemming ejection jets
    for (const h of (fx.waveHoles || [])) {
      const localT = t - h.fireAt;
      if (localT >= 0 && localT < 0.42) {
        const f = 1 - localT / 0.42;
        h.spark.visible = true;
        h.sparkMat.opacity = 0.92 * f;
        h.spark.scale.setScalar(0.8 + localT * 4.2);
        h.jet.visible = true;
        h.jetMat.opacity = 0.78 * f;
        h.jet.position.y = h.baseY + 1.6 + localT * 18.0;
        h.jet.scale.set(1 + localT * 1.5, 0.8 + localT * 3.2, 1 + localT * 1.5);
      } else {
        h.spark.visible = false;
        h.jet.visible = false;
      }
    }

    // Flash fades quickly like a detonation flash
    if (t < 0.45) {
      const f = 1 - t / 0.45;
      fx.flashMat.opacity = 0.72 * f * f;
      fx.flash.scale.setScalar(1 + t * 1.6);
    } else {
      fx.flash.visible = false;
    }

    // Shockwave ring expands outward and dissipates
    if (t < 1.25) {
      const f = 1 - t / 1.25;
      fx.ringMat.opacity = 0.52 * f;
      fx.ring.scale.setScalar(1 + t * 2.1);
    } else {
      fx.ring.visible = false;
    }

    // Dust puffs billow upward, decelerate with air drag + gravity, expand gently, and clear quickly
    const drag = Math.exp(-dt * 1.35);
    for (const p of fx.particles) {
      p.mesh.position.x += p.vx * dt;
      p.mesh.position.y += p.vy * dt;
      p.mesh.position.z += p.vz * dt;
      p.vx *= drag;
      p.vz *= drag;
      p.vy = p.vy * drag - 2.6 * dt;
      if (p.vy < -1.8) p.vy = -1.8;
      const frac = Math.min(1, t / p.life);
      p.mesh.scale.setScalar(p.r0 * (1 + p.grow * Math.sqrt(frac)));
      p.mat.opacity = Math.max(0, 0.26 * (1 - frac) * (1 - frac));
      p.mesh.visible = frac < 1;
    }

    if (t >= fx.maxAge) {
      removeGroup(fx.group);
      S.blastEffects.splice(i, 1);
    }
  }
}

// ---------------------------------------------------------------- layout
function label(text, cls = 'label') {
  const el = document.createElement('div');
  el.className = cls;
  el.textContent = text;
  return new CSS2DObject(el);
}

function removeGroup(group, disposeMaterials = true) {
  if (!group) return;
  const mats = new Set();
  group.traverse((o) => {
    if (o.element) o.element.remove();
    if (o.geometry && !o.geometry.userData?.shared) o.geometry.dispose();
    if (disposeMaterials && o.material) {
      if (Array.isArray(o.material)) o.material.forEach((m) => { if (m && !m.userData?.shared) mats.add(m); });
      else if (!o.material.userData?.shared) mats.add(o.material);
    }
  });
  for (const m of mats) m.dispose();
  scene.remove(group);
}

function outline(rect, colour, lift = 0.5) {
  const [x, y, w, l] = rect;
  const corners = [[x, y], [x + w, y], [x + w, y + l], [x, y + l], [x, y]];
  const pts = [];
  for (let c = 0; c < corners.length - 1; c++) {
    const [x0, y0] = corners[c], [x1, y1] = corners[c + 1];
    const steps = Math.max(1, Math.ceil(Math.hypot(x1 - x0, y1 - y0) / 5));
    for (let s = 0; s < steps; s++) {
      const f = s / steps;
      const px = x0 + (x1 - x0) * f, py = y0 + (y1 - y0) * f;
      pts.push(toV(px, py, heightAt(px, py) + lift));
    }
  }
  pts.push(toV(x, y, heightAt(x, y) + lift));
  return new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts),
    new THREE.LineBasicMaterial({ color: colour }));
}

function dashedLine(pts, colour) {
  const geo = new THREE.BufferGeometry().setFromPoints(pts);
  const lineMat = new THREE.LineDashedMaterial({ color: colour, dashSize: 4, gapSize: 3 });
  const line = new THREE.Line(geo, lineMat);
  line.computeLineDistances();
  return line;
}

function bpStatusOf(ref) {
  return S.lastBlueprint?.facility_status?.[ref] || 'built';
}

function buildLayout(layout) {
  S.layoutRebuildCount = (S.layoutRebuildCount || 0) + 1;
  S.layoutLabels = { dumps: new Map(), plants: new Map(), tsfs: new Map(), conveyors: new Map(), ponds: new Map() };
  removeGroup(S.layout);
  const g = new THREE.Group();
  const roadJointMat = new THREE.MeshStandardMaterial({
    color: 0xb7afa3,
    map: TEX.road,
    roughness: 0.94,
    metalness: 0.02,
  });
  const width = 12;
  const roads = layout.roads || (layout.route && layout.route.length ? [layout.route] : []);
  const laneDashMat = new THREE.LineDashedMaterial({ color: 0xfacc15, dashSize: 3.5, gapSize: 3.0, transparent: true, opacity: 0.78 });
  for (const pts of roads) {
    if (!pts || pts.length < 2) continue;
    for (let k = 0; k < pts.length - 1; k++) {
      const [x0, y0] = pts[k], [x1, y1] = pts[k + 1];
      const len = Math.hypot(x1 - x0, y1 - y0);
      if (len === 0) continue;
      const geo = new THREE.PlaneGeometry(len, width);
      const uvAttr = geo.attributes.uv;
      const repX = Math.max(1, len / 18.0);
      for (let ui = 0; ui < uvAttr.count; ui++) uvAttr.setX(ui, uvAttr.getX(ui) * repX);
      const seg = new THREE.Mesh(geo, roadJointMat);
      seg.rotation.x = -Math.PI / 2;
      seg.rotation.z = Math.atan2(y1 - y0, x1 - x0);
      seg.position.copy(toV((x0 + x1) / 2, (y0 + y1) / 2, heightAt((x0 + x1) / 2, (y0 + y1) / 2) + 0.14));
      seg.receiveShadow = true;
      g.add(seg);
      // Dashed yellow two-way traffic centerline separating loaded & empty haul lanes
      const clPts = [
        toV(x0, y0, heightAt(x0, y0) + 0.22),
        toV(x1, y1, heightAt(x1, y1) + 0.22),
      ];
      const clLine = new THREE.Line(new THREE.BufferGeometry().setFromPoints(clPts), laneDashMat);
      clLine.computeLineDistances();
      g.add(clLine);
    }
    for (const [x, y] of pts) {
      const joint = new THREE.Mesh(new THREE.CircleGeometry(width / 2, 24), roadJointMat);
      joint.rotation.x = -Math.PI / 2;
      joint.position.copy(toV(x, y, heightAt(x, y) + 0.12));
      joint.receiveShadow = true;
      g.add(joint);
    }
  }
  const pits = layout.pits || [];
  S.pitWallRamps = new Map();
  const pitRampRoadMat = new THREE.MeshLambertMaterial({ color: 0x475569 });
  const pitRampCutMat = new THREE.MeshLambertMaterial({ color: 0x6b6052 });
  const pitWindrowMat = new THREE.MeshLambertMaterial({ color: 0xf59e0b });
  const benchPadMat = new THREE.MeshLambertMaterial({ color: 0x57534e });
  for (const pit of pits) {
    g.add(outline(pit.rect, 0xf2b632));
    const [px, py, pw, pl] = pit.rect;
    // Draw stepped catch-berm terrace edge lines ONLY for benches actually excavated so far
    // (avoids fake floating wireframe boxes on unexcavated ground while clearly delineating real berms)
    const sb = Number(pit.setback_m || 0);
    const nb = Number(pit.n_benches || 1);
    const bProg = Array.isArray(pit.benches_progress) ? pit.benches_progress : null;
    if (sb > 0.1 && nb > 1) {
      for (let k = 1; k < nb; k++) {
        const opened = bProg ? ((bProg[k]?.dug_frac || 0) > 0.01) : (k < Number(pit.current_bench || 1));
        if (!opened) continue;
        const inset = k * sb;
        if (pw - 2 * inset > 2 && pl - 2 * inset > 2) {
          g.add(outline([px + inset, py + inset, pw - 2 * inset, pl - 2 * inset], 0xd9a441, 0.28));
        }
      }
    }

    // Engineered wide 10%-grade wall-hugging spiral haul ramp + pit-side safety windrow + bench working pad
    const wr = pit.wall_ramp;
    if (wr && Array.isArray(wr.points) && wr.points.length >= 2) {
      const pts = wr.points;
      const cumDist = [0];
      for (let i = 1; i < pts.length; i++) {
        const d = Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
        cumDist.push(cumDist[i - 1] + d);
      }
      const totalLen = cumDist[cumDist.length - 1];
      const rampW = Number(wr.width_m || 12.0);
      const floorZ = Number(wr.floor_z ?? pts[pts.length - 1][2]);
      const footIdx = Math.min(pts.length - 1, Number(wr.foot_index ?? (pts.length - 1)));
      const pitCx = px + pw * 0.5;
      const pitCy = py + pl * 0.5;
      S.pitWallRamps.set(pit.id, {
        id: pit.id,
        rect: pit.rect,
        points: pts,
        cumDist,
        totalLen,
        width_m: rampW,
        drop_m: Number(wr.drop_m || 0),
        floor_z: floorZ,
        foot_index: footIdx,
      });

      if (Number(wr.drop_m || 0) > 0.35) {
        // Render sloped wall-hugging haul road deck, smooth sloped cut-rock embankment wedge & inner safety windrow
        for (let i = 0; i < pts.length - 1; i++) {
          const [x1, y1, z1] = pts[i];
          const [x2, y2, z2] = pts[i + 1];
          const horiz = Math.hypot(x2 - x1, y2 - y1);
          if (horiz < 0.25) continue;
          const isWallSeg = i < footIdx;
          const wSeg = isWallSeg ? rampW : Math.min(rampW, 10.5);
          const p1 = toV(x1, y1, z1 + 0.18);
          const p2 = toV(x2, y2, z2 + 0.18);
          const seg = p2.clone().sub(p1);
          const len3 = seg.length();
          const mid = p1.clone().add(p2).multiplyScalar(0.5);
          const yaw = Math.atan2(-seg.z, seg.x);
          const pitch = Math.asin(Math.max(-0.5, Math.min(0.5, seg.y / len3)));

          const rGrp = new THREE.Group();
          rGrp.position.copy(mid);
          rGrp.rotation.order = 'YXZ';
          rGrp.rotation.y = yaw;
          rGrp.rotation.z = pitch;
          // Wide gravel running surface
          rGrp.add(box(len3 + 0.8, 0.28, wSeg, pitRampRoadMat, 0, 0, 0));

          if (isWallSeg && i >= 1) {
            // Determine which side (+Z or -Z in local frame) faces the open pit center drop-off
            const mx = (x1 + x2) * 0.5, my = (y1 + y2) * 0.5;
            const ux = (x2 - x1) / horiz, uy = (y2 - y1) / horiz;
            const leftDot = (-uy) * (pitCx - mx) + ux * (pitCy - my);
            const windrowZ = leftDot >= 0 ? -(wSeg * 0.5 - 0.45) : (wSeg * 0.5 - 0.45);
            rGrp.add(box(len3 + 0.5, 0.85, 0.85, pitWindrowMat, 0, 0.48, windrowZ));
          }
          g.add(rGrp);

          // Dashed yellow two-way lane centerline right on the spiral ramp surface
          const rcLine = new THREE.Line(
            new THREE.BufferGeometry().setFromPoints([
              toV(x1, y1, z1 + 0.36),
              toV(x2, y2, z2 + 0.36),
            ]),
            laneDashMat
          );
          rcLine.computeLineDistances();
          g.add(rcLine);

          // Smooth trapezoidal cut-rock bench support underneath sloped wall segments (zero protruding box corners!)
          if (isWallSeg && i >= 1) {
            const h1 = Math.max(0.05, z1 - floorZ);
            const h2 = Math.max(0.05, z2 - floorZ);
            if (Math.max(h1, h2) > 0.35) {
              const supShape = new THREE.Shape();
              supShape.moveTo(0, 0);
              supShape.lineTo(0, h1);
              supShape.lineTo(horiz, h2);
              supShape.lineTo(horiz, 0);
              supShape.closePath();
              const supGeo = new THREE.ExtrudeGeometry(supShape, { depth: wSeg + 0.6, bevelEnabled: false });
              supGeo.translate(0, 0, -(wSeg + 0.6) * 0.5);
              const sup = new THREE.Mesh(supGeo, pitRampCutMat);
              sup.position.copy(toV(x1, y1, floorZ));
              sup.rotation.y = yaw;
              g.add(sup);
            }
          }
        }

        // Rounded corner turnout pads where ramp bends around pit walls
        for (let i = 1; i < footIdx; i++) {
          const [cx, cy, cz] = pts[i];
          const pad = new THREE.Mesh(
            new THREE.CylinderGeometry(rampW * 0.52, rampW * 0.55, 0.26, 14),
            pitRampRoadMat
          );
          pad.position.copy(toV(cx, cy, cz + 0.16));
          g.add(pad);
        }

        // Wide, flat graded working bench pad & truck turnaround bay around the excavator
        const [exX, exY, exZ] = pts[pts.length - 1];
        const padRad = Math.min(13.5, Math.max(8.5, Math.min(pw, pl) * 0.18));
        const workPad = new THREE.Mesh(
          new THREE.CylinderGeometry(padRad, padRad + 0.8, 0.3, 18),
          benchPadMat
        );
        workPad.position.copy(toV(exX, exY, exZ + 0.14));
        g.add(workPad);
      }
    }
    // Phase 11 3D visual cue: glowing cyan dashed Target Design Floor Outline showing planned deeper benches
    if (pit.depth > 5) {
      const nB = Math.max(1, Number(pit.benches || Math.ceil(pit.depth / 5)));
      const curB = Number(pit.current_bench || 0);
      if (nB > curB + 1) {
        const batRad = (Math.max(30, Math.min(89, Number(pit.batter_angle_deg ?? 70))) * Math.PI) / 180;
        const stepIn = (5.0 / Math.tan(batRad)) + Number(pit.berm_width_m ?? 4);
        const totalIn = Math.min(Math.min(pw, pl) * 0.42, (nB - 1) * stepIn);
        const fx = px + totalIn, fy = py + totalIn;
        const fw = Math.max(8, pw - 2 * totalIn), fl = Math.max(8, pl - 2 * totalIn);
        const rimZ = S.original ? S.original[Math.floor((py + pl * 0.5) / S.cell) * S.nx + Math.floor((px + pw * 0.5) / S.cell)] : S.zRef;
        const floorZ = rimZ - pit.depth + 0.3;
        const ptsF = [
          toV(fx, fy, floorZ), toV(fx + fw, fy, floorZ),
          toV(fx + fw, fy + fl, floorZ), toV(fx, fy + fl, floorZ), toV(fx, fy, floorZ),
        ];
        const flLine = new THREE.Line(
          new THREE.BufferGeometry().setFromPoints(ptsF),
          new THREE.LineDashedMaterial({ color: 0x38bdf8, dashSize: 3.0, gapSize: 2.0, transparent: true, opacity: 0.78 })
        );
        flLine.computeLineDistances();
        g.add(flLine);
      }
    }
    // Phase 11b 3D visual cue: glowing cyan-gold dashed Phase 2 Pushback Envelope strips
    for (const sRect of (pit.pushback_rects || [])) {
      const [sx, sy, sw, sl] = sRect;
      const sz = heightAt(sx + sw * 0.5, sy + sl * 0.5) + 0.55;
      const pbPts = [
        toV(sx, sy, sz), toV(sx + sw, sy, sz), toV(sx + sw, sy + sl, sz), toV(sx, sy + sl, sz), toV(sx, sy, sz),
      ];
      const pbLine = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(pbPts),
        new THREE.LineDashedMaterial({ color: 0x38bdf8, dashSize: 3.0, gapSize: 1.8 })
      );
      pbLine.computeLineDistances();
      g.add(pbLine);
    }
    const name = `Pit ${pit.id}`;
    const batter = pit.batter_angle_deg != null ? `, ${Number(pit.batter_angle_deg)}° batter` : '';
    const berm = pit.berm_width_m != null ? `, ${Number(pit.berm_width_m)} m berm` : '';
    const pitLabel = label(`${name} (${pw}×${pl} m, ${pit.depth} m deep${batter}${berm})`, 'label label-facility');
    pitLabel.position.copy(toV(px + pw / 2, py + pl + 6, heightAt(px + pw / 2, py + pl) + 2));
    g.add(pitLabel);
    if (pit.loading_point) {
      const [lx, ly] = pit.loading_point;
      const loadLabel = label(pits.length > 1 ? `Loading ${pit.id}` : 'Loading point', 'label label-facility');
      loadLabel.position.copy(toV(lx + 8, ly - 10, heightAt(lx, ly) + 2));
      g.add(loadLabel);
    }
  }
  const dumps = layout.dumps || [];
  S.orePadRects = dumps.filter((d) => d.kind === 'ore').map((d) => d.rect);
  S.pafPadRects = dumps.filter((d) => d.waste_class === 'paf').map((d) => d.rect);
  S.topsoilPadRects = dumps.filter((d) => d.kind === 'topsoil').map((d) => d.rect);
  S.dumpRamps = [];
  S.dozers = [];
  const wasteCount = dumps.filter((d) => d.kind === 'waste' && d.waste_class !== 'paf').length;
  const pafCount = dumps.filter((d) => d.waste_class === 'paf').length;
  const topsoilCount = dumps.filter((d) => d.kind === 'topsoil').length;
  const oreCount = dumps.filter((d) => d.kind === 'ore').length;
  for (const dump of dumps) {
    const isOre = dump.kind === 'ore';
    const isPaf = dump.waste_class === 'paf';
    const isTopsoil = dump.kind === 'topsoil';
    const capState = String(dump.capacity_state || 'normal');
    const isRehab = !isTopsoil && Number(dump.rehab_frac || 0) > 0.05;
    const outlineCol = isRehab
      ? 0x22c55e
      : (capState === 'full'
        ? 0xef4444
        : (capState === 'high'
          ? 0xf59e0b
          : (isOre ? 0xffd54f : (isPaf ? 0xc084fc : (isTopsoil ? 0x4ade80 : 0xffffff)))));
    g.add(outline(dump.rect, outlineCol));
    const [dx, dy, dw, dl] = dump.rect;
    // Draw crisp engineered inter-lift catch-berm crest outlines for built waste-dump lifts
    if (!isTopsoil && Number(dump.max_built_height_m || 0) > 1.5) {
      const lh = Number(dump.lift_height || 10);
      const lBerm = Number(dump.lift_berm_m || 0);
      const repRad = (Math.max(15, Math.min(85, Number(dump.repose_deg || 37))) * Math.PI) / 180;
      const runPerLift = lh / Math.tan(repRad);
      const builtH = Number(dump.max_built_height_m || 0);
      const nBuiltLifts = Math.max(1, Math.floor((builtH + 0.4) / lh));
      const bermColor = isOre ? 0xd4a938 : (isPaf ? 0xa855f7 : 0xcbd5e1);
      for (let li = 1; li <= nBuiltLifts; li++) {
        const crestIn = li * runPerLift + (li - 1) * lBerm;
        if (dw - 2 * crestIn > 6 && dl - 2 * crestIn > 6) {
          g.add(outline([dx + crestIn, dy + crestIn, dw - 2 * crestIn, dl - 2 * crestIn], bermColor, 0.25));
        }
        if (lBerm > 0.5 && builtH > li * lh + 0.8) {
          const toeIn = li * (runPerLift + lBerm);
          if (dw - 2 * toeIn > 6 && dl - 2 * toeIn > 6) {
            g.add(outline([dx + toeIn, dy + toeIn, dw - 2 * toeIn, dl - 2 * toeIn], 0x94a3b8, 0.22));
          }
        }
      }
    }
    // Phase 13C 3D visual: lush reclaimed green vegetation cover on rehabilitated waste/PAF dumps
    if (isRehab) {
      const rf = Math.min(1.0, Number(dump.rehab_frac));
      const vegZ = heightAt(dx + dw * 0.5, dy + dl * 0.5) + 0.35;
      const vegMat = new THREE.MeshStandardMaterial({
        color: 0x3f8f47, roughness: 0.92, metalness: 0.02, transparent: true, opacity: 0.55 + 0.30 * rf,
      });
      const veg = new THREE.Mesh(new THREE.PlaneGeometry(dw * (0.5 + 0.45 * rf), dl * (0.5 + 0.45 * rf)), vegMat);
      veg.rotation.x = -Math.PI / 2;
      veg.position.copy(toV(dx + dw * 0.5, dy + dl * 0.5, vegZ));
      g.add(veg);
    }
    // Phase 11 3D visual cue: expanded engineered lift envelope wireframe when max_lifts > 3
    if (!isTopsoil && Number(dump.max_lifts || 3) > 3) {
      const baseZ = heightAt(dx + dw * 0.5, dy + dl * 0.5);
      const liftH = Number(dump.lift_height || 10);
      const targetH = Math.min(Number(dump.max_lifts) * liftH, Math.min(dw, dl) * 0.36);
      const inset = Math.min(Math.min(dw, dl) * 0.42, targetH / Math.tan((37 * Math.PI) / 180));
      const ex = dx + inset, ey = dy + inset;
      const ew = Math.max(6, dw - 2 * inset), el = Math.max(6, dl - 2 * inset);
      const ez = baseZ + targetH;
      const envPts = [
        toV(ex, ey, ez), toV(ex + ew, ey, ez), toV(ex + ew, ey + el, ez), toV(ex, ey + el, ez), toV(ex, ey, ez),
      ];
      const envLine = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(envPts),
        new THREE.LineDashedMaterial({ color: 0xfacc15, dashSize: 3.5, gapSize: 2.0, transparent: true, opacity: 0.75 })
      );
      envLine.computeLineDistances();
      g.add(envLine);
    }
    // Phase 11b 3D visual cue: glowing emerald dashed Lateral Pad Extension strip
    for (const eRect of (dump.extension_rects || [])) {
      const [ex0, ey0, ew0, el0] = eRect;
      const ez0 = heightAt(ex0 + ew0 * 0.5, ey0 + el0 * 0.5) + 0.55;
      const extPts = [
        toV(ex0, ey0, ez0), toV(ex0 + ew0, ey0, ez0), toV(ex0 + ew0, ey0 + el0, ez0), toV(ex0, ey0 + el0, ez0), toV(ex0, ey0, ez0),
      ];
      const extLine = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(extPts),
        new THREE.LineDashedMaterial({ color: 0x34d399, dashSize: 3.0, gapSize: 1.8 })
      );
      extLine.computeLineDistances();
      g.add(extLine);
    }
    let text;
    if (isOre) {
      const baseName = `Ore stockpile ${dump.id}`;
      if (dump.tonnes > 0) {
        const gTxt = S.deposit === 'copper'
          ? `${Number(dump.cu_pct || 0).toFixed(2)}% Cu`
          : (S.deposit === 'iron'
            ? `${Number(dump.fe_pct || 0).toFixed(1)}% Fe`
            : `${Number(dump.grade_gt || 0).toFixed(2)} g/t`);
        text = `${baseName} (${fmt(dump.tonnes)} t @ ${gTxt})`;
      } else {
        text = baseName;
      }
    } else if (isPaf) {
      const baseName = `PAF dump ${dump.id}`;
      text = dump.tonnes > 0 ? `${baseName} (${fmt(dump.tonnes)} t PAF)` : baseName;
    } else if (isTopsoil) {
      const baseName = `Topsoil pile ${dump.id}`;
      text = dump.tonnes > 0 ? `${baseName} (${fmt(dump.tonnes)} t saved)` : baseName;
    } else {
      text = `Waste dump ${dump.id}`;
    }
    const dumpLabel = label(text, 'label label-facility');
    dumpLabel.position.copy(toV(dx + dw / 2, dy - 8, heightAt(dx + dw / 2, dy) + 2));
    g.add(dumpLabel);
    S.layoutLabels?.dumps?.set(dump.id, dumpLabel.element);

    // Engineered gravel access ramp, top multi-bay tipping pad, crest safety berm & spreading dozer
    if (!isTopsoil && (dump.tip_point || dump.tonnes > 0)) {
      const tipX = dump.tip_point ? Number(dump.tip_point[0]) : dx - 4;
      const tipY = dump.tip_point ? Number(dump.tip_point[1]) : dy + dl / 2;
      // Pick clean perpendicular inward normal from whichever rect side the haul road meets
      const sideDists = [
        { d: Math.abs(tipX - dx), ux: 1, uy: 0, ex: dx, ey: Math.max(dy + 12, Math.min(dy + dl - 12, tipY)) },
        { d: Math.abs(tipX - (dx + dw)), ux: -1, uy: 0, ex: dx + dw, ey: Math.max(dy + 12, Math.min(dy + dl - 12, tipY)) },
        { d: Math.abs(tipY - dy), ux: 0, uy: 1, ex: Math.max(dx + 12, Math.min(dx + dw - 12, tipX)), ey: dy },
        { d: Math.abs(tipY - (dy + dl)), ux: 0, uy: -1, ex: Math.max(dx + 12, Math.min(dx + dw - 12, tipX)), ey: dy + dl },
      ];
      sideDists.sort((a, b) => a.d - b.d);
      const { ux, uy, ex: edgeX, ey: edgeY } = sideDists[0];
      const lx = -uy, ly = ux; // lateral axis along the crest
      const spanIn = ux !== 0 ? dw : dl;
      const spanLat = ux !== 0 ? dl : dw;
      const rampYaw = Math.atan2(uy, ux);
      const loadMat = isOre ? ORE_LOAD : (isPaf ? PAF_LOAD : WASTE_LOAD);
      const rampRoadMat = new THREE.MeshLambertMaterial({ color: 0x4b5563 });
      const rampFillMat = new THREE.MeshLambertMaterial({ color: isOre ? 0xb59b5c : (isPaf ? 0x6b5b7b : 0x7c766d) });
      const bermMat = new THREE.MeshLambertMaterial({ color: 0xf59e0b });

      // Start ramp at surface road end and climb smoothly onto the active lift ONLY once material has risen
      const roadGap = Math.max(5.0, Math.min(11.0, Math.hypot(tipX - edgeX, tipY - edgeY) + 4.0));
      const startX = edgeX - ux * roadGap;
      const startY = edgeY - uy * roadGap;
      const roadZ = heightAt(startX, startY);

      // Scan inward along (ux, uy) to find the nearest solid flat plateau of the active lift (never overhang!)
      let topX = edgeX + ux * 10.0;
      let topY = edgeY + uy * 10.0;
      let topZ = heightAt(topX, topY);
      let bestDist = 10.0;
      const maxScan = Math.min(spanIn * 0.44, 30.0);
      for (let d = 8.0; d <= maxScan; d += 2.0) {
        const sx = edgeX + ux * d;
        const sy = edgeY + uy * d;
        const sz = heightAt(sx, sy);
        if (sz > topZ + 0.25) {
          topZ = sz;
          bestDist = d;
        }
      }
      // Pull the top landing back slightly onto the solid crest so the turnaround pad NEVER overhangs a drop-off
      const deckIn = Math.max(8.0, bestDist - 2.0);
      topX = edgeX + ux * deckIn;
      topY = edgeY + uy * deckIn;
      topZ = heightAt(topX, topY);
      const rise = Math.max(0, topZ - roadZ);
      const rampLen = Math.hypot(topX - startX, topY - startY);

      const rampPts = [];
      if (rise > 0.6) {
        // Build ONE smooth sloped earthwork wedge (ExtrudeGeometry) + clean continuous road surface (zero stairs!)
        const nSegs = 8;
        for (let si = 0; si <= nSegs; si++) {
          const frac = si / nSegs;
          const rx = startX + ux * (rampLen * frac);
          const ry = startY + uy * (rampLen * frac);
          const linZ = roadZ + rise * frac;
          const terrZ = heightAt(rx, ry);
          const rz = si === 0 ? roadZ : (si === nSegs ? topZ : Math.max(linZ, terrZ + 0.15));
          rampPts.push({ x: rx, y: ry, z: rz });
        }
        // Smooth earthwork side-profile extruded across ramp width (12.6 m), tucked 0.12 m below road deck
        const profile = new THREE.Shape();
        profile.moveTo(0, 0);
        for (let si = 0; si <= nSegs; si++) {
          const lxPos = (si / nSegs) * rampLen;
          const lyPos = Math.max(0, rampPts[si].z - roadZ);
          profile.lineTo(lxPos, lyPos);
        }
        profile.lineTo(rampLen, 0);
        profile.closePath();
        const wedgeGeo = new THREE.ExtrudeGeometry(profile, { depth: 12.6, bevelEnabled: false });
        wedgeGeo.translate(0, 0, -6.3);
        const wedgeMesh = new THREE.Mesh(wedgeGeo, rampFillMat);
        wedgeMesh.position.copy(toV(startX, startY, roadZ));
        wedgeMesh.rotation.y = rampYaw;
        g.add(wedgeMesh);

        // Smooth contiguous road deck strips + yellow shoulder safety berms flush on top of the earthwork wedge
        for (let si = 0; si < nSegs; si++) {
          const a = rampPts[si], b = rampPts[si + 1];
          const pA = toV(a.x, a.y, a.z + 0.22);
          const pB = toV(b.x, b.y, b.z + 0.22);
          const seg = pB.clone().sub(pA);
          const segLen = Math.max(0.4, seg.length());
          const segMid = pA.clone().add(pB).multiplyScalar(0.5);
          const pitch = Math.asin(Math.max(-0.62, Math.min(0.62, seg.y / segLen)));
          const rGrp = new THREE.Group();
          rGrp.position.copy(segMid);
          rGrp.rotation.order = 'YXZ';
          rGrp.rotation.y = rampYaw;
          rGrp.rotation.z = pitch;
          rGrp.add(box(segLen + 0.25, 0.24, 10.6, rampRoadMat, 0, 0, 0));
          rGrp.add(box(segLen + 0.25, 0.72, 0.75, bermMat, 0, 0.42, -5.55));
          rGrp.add(box(segLen + 0.25, 0.72, 0.75, bermMat, 0, 0.42, 5.55));
          g.add(rGrp);
        }
      } else {
        // Ground-level entry apron when dump is empty / just starting Lift 1 (no floating ramp!)
        topX = edgeX + ux * 6.0;
        topY = edgeY + uy * 6.0;
        topZ = heightAt(topX, topY);
        const entryLen = Math.hypot(topX - startX, topY - startY);
        const entryRoad = new THREE.Mesh(new THREE.BoxGeometry(entryLen, 0.22, 11.0), rampRoadMat);
        entryRoad.position.copy(toV((startX + topX) * 0.5, (startY + topY) * 0.5, roadZ + 0.14));
        entryRoad.rotation.y = rampYaw;
        g.add(entryRoad);
        rampPts.push({ x: startX, y: startY, z: roadZ }, { x: topX, y: topY, z: topZ });
      }

      // Seat the top tipping pad strictly on solid deck (zero diving-board overhang!)
      let solidDeck = 0.0;
      for (let d = 0.5; d <= 8.5; d += 0.5) {
        const tz = heightAt(topX + ux * d, topY + uy * d);
        if (Math.abs(tz - topZ) <= 1.0) solidDeck = d;
        else break;
      }
      const padDepth = Math.max(2.0, solidDeck - 0.5);
      const padW = Math.min(spanLat - 12, 22);
      const apronCenterX = topX + ux * (padDepth * 0.5);
      const apronCenterY = topY + uy * (padDepth * 0.5);
      const crestX = topX + ux * Math.max(1.0, solidDeck - 0.2);
      const crestY = topY + uy * Math.max(1.0, solidDeck - 0.2);
      const crestGroundZ = heightAt(crestX, crestY);
      const apronZ = Math.min(topZ, heightAt(apronCenterX, apronCenterY), crestGroundZ + 0.8);
      const apron = new THREE.Mesh(new THREE.BoxGeometry(padDepth + 0.8, 0.24, padW), rampRoadMat);
      apron.position.copy(toV(apronCenterX, apronCenterY, apronZ + 0.14));
      apron.rotation.y = rampYaw;
      g.add(apron);

      // Sloped rock-fill safety windrow along the outer shoulders ONLY once an elevated drop-off exists (rise > 1.2 m).
      // Keeps the center dozer push-slot open so trucks short-dump onto the deck and the dozer pushes loads forward cleanly!
      const crestZ = Math.min(apronZ, crestGroundZ);
      if (rise > 1.2) {
        const bermShape = new THREE.Shape();
        bermShape.moveTo(-0.9, 0);
        bermShape.lineTo(-0.35, 0.95);
        bermShape.lineTo(0.35, 0.95);
        bermShape.lineTo(0.9, 0);
        bermShape.closePath();
        const wingW = Math.max(3.0, padW * 0.34);
        const slotGap = Math.min(6.5, padW * 0.28);
        for (const sideSign of [-1, 1]) {
          const bGeo = new THREE.ExtrudeGeometry(bermShape, { depth: wingW, bevelEnabled: false });
          bGeo.translate(0, 0, -wingW * 0.5);
          const bMesh = new THREE.Mesh(bGeo, rampFillMat);
          const latShift = sideSign * (slotGap * 0.5 + wingW * 0.5);
          const bx = crestX + ux * 0.5 + lx * latShift;
          const by = crestY + uy * 0.5 + ly * latShift;
          bMesh.position.copy(toV(bx, by, Math.min(crestZ, heightAt(bx, by)) + 0.05));
          bMesh.rotation.y = rampYaw;
          g.add(bMesh);
          // Subtle yellow reflective safety marker post on each windrow shoulder
          const post = new THREE.Mesh(new THREE.CylinderGeometry(0.12, 0.14, 1.45, 6), bermMat);
          post.position.copy(toV(bx, by, Math.min(crestZ, heightAt(bx, by)) + 0.95));
          g.add(post);
        }
      }

      // Freshly tipped muckpile mound right at the truck tailgate line on the open pad (only visible once dumped)
      const moundScale = dump.tonnes > 0 ? 1.0 : 0.001;
      const moundX = crestX - ux * 0.4;
      const moundY = crestY - uy * 0.4;
      const mound = new THREE.Mesh(new THREE.ConeGeometry(3.4, 1.7, 10), loadMat);
      mound.visible = dump.tonnes > 0;
      mound.scale.set(moundScale, moundScale, moundScale);
      mound.position.copy(toV(moundX, moundY, heightAt(moundX, moundY) + 0.7));
      g.add(mound);

      // Record ramp & top-deck tipping bays for smooth truck climbing and non-overlapping bays
      S.dumpRamps.push({
        id: dump.id,
        tipX, tipY,
        startX, startY, roadZ,
        topX, topY, topZ: apronZ,
        crestX, crestY,
        ux, uy, lx, ly,
        rampLen, rampYaw, rampPts,
        maxLat: Math.max(5.5, padW * 0.34),
      });

      // Tracked spreading bulldozer staged on the same open tipping deck so it can push dumped loads forward
      let activePush = 6.0;
      if (dump.tonnes > 0) {
        const maxP = Math.min(20.0, Math.max(6.0, spanIn - deckIn - 10.0));
        for (let d = 2.0; d <= maxP; d += 2.0) {
          const px = crestX + ux * d;
          const py = crestY + uy * d;
          if (px < dx + 3 || px > dx + dw - 3 || py < dy + 3 || py > dy + dl - 3) break;
          if (heightAt(px, py) > roadZ + 0.35) activePush = d;
        }
      }
      const dozer = makeDozer(loadMat);
      const dzTag = label(`DZ${dump.id}`);
      dzTag.position.set(0, 5.4, 0);
      dozer.obj.add(dzTag);
      g.add(dozer.obj);
      const st = S.dozerPhases.get(dump.id) || { phase: (dump.id * 0.31) % 1, slot: 0 };
      S.dozerPhases.set(dump.id, st);
      S.dozers.push({
        id: dump.id,
        obj: dozer.obj,
        bladePivot: dozer.bladePivot,
        wedge: dozer.wedge,
        mound,
        edgeX: crestX + ux * 4.5,
        edgeY: crestY + uy * 4.5,
        ux, uy, lx, ly,
        parkLat: Math.min(8.5, padW * 0.36),
        pushDist: Math.max(5.0, activePush),
        active: dump.tonnes > 0 || Boolean(dump.tip_point),
        hasMaterial: dump.tonnes > 0,
        state: st,
      });
    }
  }

  // Render processing plants with route-specific 3D industrial PBR silhouettes + live agitators & stack vapor.
  const plants = layout.plants || [];
  S.plantAgitators = [];
  S.plantVapors = [];
  const padMat = new THREE.MeshStandardMaterial({ color: 0x767f87, roughness: 0.92, metalness: 0.04 });
  const hallMat = new THREE.MeshStandardMaterial({ color: 0x3b7699, map: TEX.steel, roughness: 0.48, metalness: 0.35 });
  const roofMat = new THREE.MeshStandardMaterial({ color: 0xb0c2d4, roughness: 0.42, metalness: 0.45 });
  const tankMat = new THREE.MeshStandardMaterial({ color: 0xd6dfe8, roughness: 0.30, metalness: 0.62 });
  const agitatorMat = new THREE.MeshStandardMaterial({ color: 0xf59e0b, roughness: 0.4, metalness: 0.5 });
  const stackMat = new THREE.MeshStandardMaterial({ color: 0x475569, roughness: 0.55, metalness: 0.45 });
  const vaporMat = new THREE.MeshBasicMaterial({ color: 0xf1f5f9, transparent: true, opacity: 0.38, depthWrite: false });
  const leachMat = new THREE.MeshStandardMaterial({ color: 0x8b6b43, roughness: 0.95, metalness: 0.02 });
  const linerMat = new THREE.MeshStandardMaterial({ color: 0x222831, roughness: 0.72, metalness: 0.10 });
  const plsMat = new THREE.MeshStandardMaterial({ color: 0x06b6d4, roughness: 0.20, metalness: 0.15 });
  const ironMat = new THREE.MeshStandardMaterial({ color: 0x994e3d, map: TEX.steel, roughness: 0.55, metalness: 0.32 });
  for (const pl of plants) {
    if (bpStatusOf(`plant:${pl.id}`) !== 'built') continue;
    const rt = pl.route || 'cil';
    g.add(outline(pl.rect, rt === 'heap_leach' ? 0xf59e0b : (rt === 'beneficiation' ? 0xf97316 : 0x26c6da)));
    const [px, py, pw, plLen] = pl.rect;
    const z0 = heightAt(px + pw / 2, py + plLen / 2);

    if (rt === 'heap_leach') {
      const liner = new THREE.Mesh(new THREE.BoxGeometry(pw * 0.96, 0.5, plLen * 0.96), linerMat);
      liner.position.copy(toV(px + pw / 2, py + plLen / 2, z0 + 0.25));
      g.add(liner);
      const heap1 = new THREE.Mesh(new THREE.BoxGeometry(pw * 0.66, 5.0, plLen * 0.78), leachMat);
      heap1.position.copy(toV(px + pw * 0.38, py + plLen / 2, z0 + 3.0));
      g.add(heap1);
      const heap2 = new THREE.Mesh(new THREE.BoxGeometry(pw * 0.48, 3.5, plLen * 0.58), leachMat);
      heap2.position.copy(toV(px + pw * 0.38, py + plLen / 2, z0 + 7.2));
      g.add(heap2);
      const pls = new THREE.Mesh(new THREE.BoxGeometry(pw * 0.18, 1.2, plLen * 0.55), plsMat);
      pls.position.copy(toV(px + pw * 0.84, py + plLen / 2, z0 + 0.9));
      g.add(pls);
    } else if (rt === 'flotation') {
      const pad = new THREE.Mesh(new THREE.BoxGeometry(pw * 0.94, 0.8, plLen * 0.94), padMat);
      pad.position.copy(toV(px + pw / 2, py + plLen / 2, z0 + 0.4));
      g.add(pad);
      const hall = new THREE.Mesh(new THREE.BoxGeometry(pw * 0.44, 11, plLen * 0.58), hallMat);
      hall.position.copy(toV(px + pw * 0.27, py + plLen * 0.5, z0 + 6.3));
      g.add(hall);
      // Circular tailings thickener with rotating rake bridge
      const thickR = Math.min(pw * 0.18, plLen * 0.34, 12);
      const thick = new THREE.Mesh(new THREE.CylinderGeometry(thickR, thickR, 4.5, 20), tankMat);
      thick.position.copy(toV(px + pw * 0.74, py + plLen * 0.5, z0 + 3.0));
      g.add(thick);
      const rake = new THREE.Group();
      rake.position.copy(toV(px + pw * 0.74, py + plLen * 0.5, z0 + 5.4));
      rake.add(box(thickR * 1.85, 0.35, 0.6, agitatorMat, 0, 0, 0));
      g.add(rake);
      S.plantAgitators.push({ obj: rake, speed: 0.7 });
    } else if (rt === 'beneficiation') {
      const pad = new THREE.Mesh(new THREE.BoxGeometry(pw * 0.94, 0.8, plLen * 0.94), padMat);
      pad.position.copy(toV(px + pw / 2, py + plLen / 2, z0 + 0.4));
      g.add(pad);
      const crusher = new THREE.Mesh(new THREE.BoxGeometry(pw * 0.24, 15, plLen * 0.45), ironMat);
      crusher.position.copy(toV(px + pw * 0.22, py + plLen * 0.5, z0 + 8.3));
      g.add(crusher);
      const screen = new THREE.Mesh(new THREE.BoxGeometry(pw * 0.34, 9, plLen * 0.52), hallMat);
      screen.position.copy(toV(px + pw * 0.62, py + plLen * 0.5, z0 + 5.3));
      g.add(screen);
    } else {
      const pad = new THREE.Mesh(new THREE.BoxGeometry(pw * 0.94, 0.8, plLen * 0.94), padMat);
      pad.position.copy(toV(px + pw / 2, py + plLen / 2, z0 + 0.4));
      g.add(pad);
      const hallW = pw * 0.46, hallH = 12, hallL = plLen * 0.62;
      const hall = new THREE.Mesh(new THREE.BoxGeometry(hallW, hallH, hallL), hallMat);
      hall.position.copy(toV(px + pw * 0.28, py + plLen * 0.5, z0 + 0.8 + hallH / 2));
      g.add(hall);
      const roof = new THREE.Mesh(new THREE.BoxGeometry(hallW + 1, 1.0, hallL + 1), roofMat);
      roof.position.copy(toV(px + pw * 0.28, py + plLen * 0.5, z0 + 0.8 + hallH + 0.5));
      g.add(roof);
      // Exhaust/vapor stack on mill hall roof
      const stackX = px + pw * 0.16, stackY = py + plLen * 0.65;
      const stackTopZ = z0 + 0.8 + hallH + 6.5;
      const stack = new THREE.Mesh(new THREE.CylinderGeometry(0.95, 1.25, 6.2, 12), stackMat);
      stack.position.copy(toV(stackX, stackY, z0 + 0.8 + hallH + 3.4));
      g.add(stack);
      for (let vi = 0; vi < 4; vi++) {
        const puff = new THREE.Mesh(new THREE.SphereGeometry(1.3, 8, 6), vaporMat.clone());
        puff.position.copy(toV(stackX, stackY, stackTopZ + vi * 2.5));
        puff.visible = false;
        g.add(puff);
        S.plantVapors.push({ mesh: puff, base: toV(stackX, stackY, stackTopZ), phase: vi / 4 });
      }
      const tankR = Math.min(pw * 0.08, plLen * 0.14, 5.5);
      const tankH = 9;
      for (let ti = 0; ti < 4; ti++) {
        const tx = px + pw * (0.62 + (ti % 2) * 0.20);
        const ty = py + plLen * (0.33 + Math.floor(ti / 2) * 0.34);
        const tank = new THREE.Mesh(new THREE.CylinderGeometry(tankR, tankR, tankH, 14), tankMat);
        tank.position.copy(toV(tx, ty, z0 + 0.8 + tankH / 2));
        g.add(tank);
        // Spinning CIL leach tank agitator paddle + drive gearbox on top rim
        const ag = new THREE.Group();
        ag.position.copy(toV(tx, ty, z0 + 0.8 + tankH + 0.35));
        ag.add(box(tankR * 1.75, 0.28, 0.45, agitatorMat, 0, 0, 0));
        ag.add(box(0.45, 0.28, tankR * 1.75, agitatorMat, 0, 0, 0));
        ag.add(box(0.9, 0.9, 0.9, stackMat, 0, 0.55, 0));
        g.add(ag);
        S.plantAgitators.push({ obj: ag, speed: 1.5 + (ti % 2) * 0.35 });
      }
    }
    const prodTxt = pl.fe_recovered_t > 0
      ? `${fmt(pl.fe_recovered_t)} t Fe`
      : (pl.cu_recovered_t > 0 && pl.gold_recovered_oz > 0
        ? `${fmt(pl.gold_recovered_oz, 1)} oz Au · ${fmt(pl.cu_recovered_t, 1)} t Cu`
        : (pl.cu_recovered_t > 0 ? `${fmt(pl.cu_recovered_t, 1)} t Cu` : `${fmt(pl.gold_recovered_oz, 1)} oz Au`));
    const plLabel = label(`${pl.route_label || 'Plant'} ${pl.id} (${fmt(pl.throughput_tpd)} t/d · ${pl.state} · ${prodTxt})`, 'label label-facility');
    plLabel.position.copy(toV(px + pw / 2, py + plLen + 5, z0 + 15));
    g.add(plLabel);
    S.layoutLabels?.plants?.set(pl.id, plLabel.element);
  }

  // Render Tailings Storage Facilities (perimeter embankments + sandy tailings beach + scaled decant supernatant pond + live slurry spigot).
  const tsfs = layout.tsfs || [];
  S.tsfRects = tsfs.map((t) => t.rect);
  S.tsfSpigots = [];
  S.tsfPonds = [];
  S.flowPulses = [];
  S.pumpBeacons = [];
  const damMat = new THREE.MeshStandardMaterial({ color: 0x827665, map: TEX.terrain, roughness: 0.94, metalness: 0.02 });
  const beachMat = new THREE.MeshStandardMaterial({ color: 0xb9aa90, map: TEX.terrain, roughness: 0.95, metalness: 0.01 });
  const pondMat = new THREE.MeshStandardMaterial({ color: 0x0ea5e9, map: TEX.water, roughness: 0.14, metalness: 0.16, transparent: true, opacity: 0.78, side: THREE.DoubleSide });
  const slurryFoamMat = new THREE.MeshBasicMaterial({ color: 0xe2d9c8, transparent: true, opacity: 0.68, depthWrite: false });
  for (const tsf of tsfs) {
    if (bpStatusOf(`tsf:${tsf.id}`) !== 'built') continue;
    const fb = Number(tsf.freeboard_m ?? 10);
    const tsfOutlineCol = fb < 0.5 ? 0xef4444 : (fb < 2.0 ? 0xf59e0b : 0x38bdf8);
    g.add(outline(tsf.rect, tsfOutlineCol));
    const [tx, ty, tw, tl] = tsf.rect;
    const baseZ = tsf.base_elevation_m ?? S.original[0];
    const h = tsf.dam_height_m || 15;
    const wallT = 4;
    const inW = Math.max(4, tw - wallT);
    const inL = Math.max(4, tl - wallT);
    const baseH = Math.min(h, Number(tsf.base_dam_height_m ?? h));
    const raisedH = Math.max(0, h - baseH);
    const raiseCollarMat = new THREE.MeshStandardMaterial({ color: 0xafa088, map: TEX.terrain, roughness: 0.90, metalness: 0.04 });
    // South & North embankments (base + distinct compacted-rockfill crest raise collar when raised!)
    for (const wy of [ty, ty + tl]) {
      const wall = new THREE.Mesh(new THREE.BoxGeometry(tw + wallT, baseH, wallT), damMat);
      wall.position.copy(toV(tx + tw / 2, wy, baseZ + baseH / 2));
      g.add(wall);
      if (raisedH > 0.05) {
        const collar = new THREE.Mesh(new THREE.BoxGeometry(tw + wallT * 0.95, raisedH, wallT * 0.92), raiseCollarMat);
        collar.position.copy(toV(tx + tw / 2, wy, baseZ + baseH + raisedH / 2));
        g.add(collar);
      }
    }
    // West & East embankments
    for (const wx of [tx, tx + tw]) {
      const wall = new THREE.Mesh(new THREE.BoxGeometry(wallT, baseH, tl), damMat);
      wall.position.copy(toV(wx, ty + tl / 2, baseZ + baseH / 2));
      g.add(wall);
      if (raisedH > 0.05) {
        const collar = new THREE.Mesh(new THREE.BoxGeometry(wallT * 0.92, raisedH, tl), raiseCollarMat);
        collar.position.copy(toV(wx, ty + tl / 2, baseZ + baseH + raisedH / 2));
        g.add(collar);
      }
    }
    // Staged raise construction target wireframe while progressive embankment raise is underway
    if (tsf.raise_target_height_m != null && Number(tsf.raise_target_height_m) > h + 0.05) {
      const tgtZ = baseZ + Number(tsf.raise_target_height_m);
      const rPts = [
        toV(tx, ty, tgtZ), toV(tx + tw, ty, tgtZ), toV(tx + tw, ty + tl, tgtZ), toV(tx, ty + tl, tgtZ), toV(tx, ty, tgtZ),
      ];
      const rLine = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(rPts),
        new THREE.LineDashedMaterial({ color: 0xf59e0b, dashSize: 4.0, gapSize: 2.0 })
      );
      rLine.computeLineDistances();
      g.add(rLine);
    }
    // Active TSF Freeboard Setpoint 3D Ring along inner embankment walls
    if (tsf.target_freeboard_m != null) {
      const spZ = baseZ + Math.max(0.4, h - Number(tsf.target_freeboard_m));
      const padIn = wallT * 0.55;
      const spPts = [
        toV(tx + padIn, ty + padIn, spZ), toV(tx + tw - padIn, ty + padIn, spZ),
        toV(tx + tw - padIn, ty + tl - padIn, spZ), toV(tx + padIn, ty + tl - padIn, spZ),
        toV(tx + padIn, ty + padIn, spZ),
      ];
      const spLine = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(spPts),
        new THREE.LineDashedMaterial({ color: 0x34d399, dashSize: 3.0, gapSize: 1.5 })
      );
      spLine.computeLineDistances();
      g.add(spLine);
    }
    // Settled sandy tailings beach floor (sloping gently downward from East spigot toward West decant end)
    const beachElev = Number(tsf.beach_elevation_m ?? baseZ);
    const beachZ = Math.max(baseZ + 0.12, beachElev + 0.08);
    if (Number(tsf.solids_t || 0) > 10 || beachElev > baseZ + 0.05) {
      const beachMesh = new THREE.Mesh(new THREE.PlaneGeometry(inW, inL), beachMat);
      beachMesh.rotation.x = -Math.PI / 2;
      beachMesh.position.copy(toV(tx + tw / 2, ty + tl / 2, beachZ));
      g.add(beachMesh);
    }
    // Supernatant decant pond: smooth footprint & opacity scaled by real volume (>= 5 m3 prevents 0/1 m3 strobe!)
    const pondVol = Number(tsf.pond_volume_m3 || 0);
    if (pondVol >= 5.0) {
      const fullRefM3 = Math.max(1500, inW * inL * 1.6);
      const vFrac = Math.max(0, Math.min(1, pondVol / fullRefM3));
      const pondW = inW * (0.28 + 0.72 * Math.sqrt(vFrac));
      const pondL = inL * (0.45 + 0.55 * Math.sqrt(vFrac));
      const pMat = pondMat.clone();
      pMat.opacity = 0.50 + 0.36 * Math.min(1, vFrac * 2.2);
      const pond = new THREE.Mesh(new THREE.PlaneGeometry(pondW, pondL), pMat);
      pond.rotation.x = -Math.PI / 2;
      // Always render cleanly above the settled beach floor so the decant pool never hides under tailings!
      const pondZ = Math.max(beachZ + 0.24, (tsf.pond_elevation_m ?? baseZ + 0.2) + 0.20);
      // Anchor decant pool toward West side opposite the East slurry discharge spigot
      const pondCx = tx + wallT * 0.5 + pondW * 0.5 + 0.2;
      pond.position.copy(toV(pondCx, ty + tl / 2, pondZ));
      g.add(pond);
      S.tsfPonds.push({ mesh: pond, baseY: pondZ - S.zRef });
      // Floating decant return-water barge on West edge of TSF pool
      const barge = new THREE.Mesh(
        new THREE.BoxGeometry(5.5, 1.4, 3.6),
        new THREE.MeshStandardMaterial({ color: 0xf59e0b, roughness: 0.5, metalness: 0.35 }),
      );
      barge.position.copy(toV(tx + wallT * 0.5 + 4.5, ty + tl / 2, pondZ + 0.55));
      g.add(barge);
      S.tsfPonds.push({ mesh: barge, baseY: pondZ + 0.55 - S.zRef });
    }
    // V86: 4-station rotating perimeter tailings slurry spigot manifold along East crest
    const spigFracs = [0.22, 0.41, 0.59, 0.78];
    const activeSpig = Number(tsf.active_spigot_index ?? 0) % spigFracs.length;
    const spigX = tx + tw - 2.0;
    const spigZ = baseZ + h - 0.8;
    const streamH = Math.max(2.0, spigZ - beachZ);
    for (let si = 0; si < spigFracs.length; si++) {
      const sy = ty + tl * spigFracs[si];
      const nozzle = new THREE.Mesh(
        new THREE.CylinderGeometry(0.38, 0.44, 4.6, 8),
        si === activeSpig ? agitatorMat : stackMat
      );
      nozzle.rotation.z = Math.PI / 2;
      nozzle.position.copy(toV(spigX, sy, spigZ));
      g.add(nozzle);
      if (si === activeSpig) {
        const fan = new THREE.Mesh(new THREE.CylinderGeometry(0.45, 2.2, streamH, 10, 1, true), slurryFoamMat.clone());
        fan.rotation.z = -0.28;
        fan.position.copy(toV(spigX - 3.0, sy, beachZ + streamH * 0.5));
        fan.visible = false;
        g.add(fan);
        S.tsfSpigots.push({ mesh: fan, phase: si * 1.1 });
      }
    }
    const tsfLabel = label(
      `TSF ${tsf.id} (${fmt(tsf.solids_t)} t · pond ${fmt(tsf.pond_volume_m3)} m³ · FB ${Number(tsf.freeboard_m).toFixed(1)} m)`,
      'label label-facility'
    );
    tsfLabel.position.copy(toV(tx + tw / 2, ty + tl + 6, baseZ + h + 3));
    g.add(tsfLabel);
    S.layoutLabels?.tsfs?.set(tsf.id, tsfLabel.element);
  }

  // Helper: check if a 2D segment crosses or passes near any haul road (so conveyors build an 8.5 m truck overpass!)
  const distPtSeg2D = (px, py, ax, ay, bx, by) => {
    const vx = bx - ax, vy = by - ay;
    const l2 = vx * vx + vy * vy;
    const t = l2 < 1e-6 ? 0 : Math.max(0, Math.min(1, ((px - ax) * vx + (py - ay) * vy) / l2));
    return Math.hypot(px - (ax + t * vx), py - (ay + t * vy));
  };
  const segsCross2D = (a1x, a1y, a2x, a2y, b1x, b1y, b2x, b2y) => {
    const ccw = (p1x, p1y, p2x, p2y, p3x, p3y) => (p3y - p1y) * (p2x - p1x) > (p2y - p1y) * (p3x - p1x);
    return (ccw(a1x, a1y, b1x, b1y, b2x, b2y) !== ccw(a2x, a2y, b1x, b1y, b2x, b2y)) &&
           (ccw(a1x, a1y, a2x, a2y, b1x, b1y) !== ccw(a1x, a1y, a2x, a2y, b2x, b2y));
  };
  const ptNearAnyRoad = (px, py, pad = 7.5) => {
    for (const rPts of roads) {
      if (!rPts || rPts.length < 2) continue;
      for (let ri = 0; ri < rPts.length - 1; ri++) {
        if (distPtSeg2D(px, py, rPts[ri][0], rPts[ri][1], rPts[ri + 1][0], rPts[ri + 1][1]) < pad) return true;
      }
    }
    return false;
  };
  const segCrossesAnyRoad = (x1, y1, x2, y2) => {
    for (const rPts of roads) {
      if (!rPts || rPts.length < 2) continue;
      for (let ri = 0; ri < rPts.length - 1; ri++) {
        const [rx1, ry1] = rPts[ri], [rx2, ry2] = rPts[ri + 1];
        if (segsCross2D(x1, y1, x2, y2, rx1, ry1, rx2, ry2)) return true;
        if (distPtSeg2D(0.5 * (x1 + x2), 0.5 * (y1 + y2), rx1, ry1, rx2, ry2) < 9.0) return true;
      }
    }
    return false;
  };

  // Render Ore Conveyors (elevated steel truss gallery + road-overpass gantries + troughed belt + ore lumps + snug ROM hopper + wheel loader).
  S.conveyorBelts = [];
  S.loaders = [];
  const trussMat = new THREE.MeshLambertMaterial({ color: 0x64748b });
  const beltMat = new THREE.MeshLambertMaterial({ color: 0x1e293b });
  const oreRibbonMat = new THREE.MeshLambertMaterial({ color: 0xeab308 });
  const hopperSteelMat = new THREE.MeshLambertMaterial({ color: 0x475569 });
  const grizzlyMat = new THREE.MeshLambertMaterial({ color: 0x1e293b });
  for (const cv of layout.conveyors || []) {
    const pts = cv.points || [];
    if (pts.length < 2) continue;
    const spObj = dumps.find((d) => d.id === cv.stockpile_id) || dumps.find((d) => d.kind === 'ore');
    let ox = pts[1][0] - pts[0][0];
    let oy = pts[1][1] - pts[0][1];
    const oLen = Math.hypot(ox, oy);
    if (oLen > 0.1) { ox /= oLen; oy /= oLen; }
    else { ox = -1; oy = 0; }
    // Place hopper snug at natural ground 8.5 m outside stockpile toe so wheel loader bridges directly to the ore pile!
    const hx = pts[0][0] + ox * 8.5;
    const hy = pts[0][1] + oy * 8.5;
    const hz = heightAt(hx, hy);
    const drawPts = [[hx, hy], ...pts.slice(1)];
    for (let i = 0; i < drawPts.length - 1; i++) {
      const [x1, y1] = drawPts[i], [x2, y2] = drawPts[i + 1];
      const hasRoadCross = segCrossesAnyRoad(x1, y1, x2, y2);
      // Elevate to 8.5 m haul-truck overpass clearance whenever crossing a haul road!
      const elev = hasRoadCross ? 8.5 : 3.6;
      const z1 = (i === 0 ? Math.max(hz + 3.2, hasRoadCross ? hz + 7.2 : hz + 3.2) : heightAt(x1, y1) + elev);
      const z2 = heightAt(x2, y2) + elev;
      const p1 = toV(x1, y1, z1), p2 = toV(x2, y2, z2);
      const seg = p2.clone().sub(p1);
      const len = seg.length();
      if (len < 0.2) continue;
      const mid = p1.clone().add(p2).multiplyScalar(0.5);
      const yaw = Math.atan2(-seg.z, seg.x);
      const pitch = Math.asin(Math.max(-1, Math.min(1, seg.y / len)));
      const grp = new THREE.Group();
      grp.position.copy(mid);
      grp.rotation.order = 'YXZ';
      grp.rotation.y = yaw;
      grp.rotation.z = pitch;
      grp.add(box(len, 0.85, 2.3, trussMat, 0, -0.35, 0));
      grp.add(box(len, 0.28, 1.5, beltMat, 0, 0.12, 0));
      grp.add(box(len * 0.98, 0.28, 0.9, oreRibbonMat, 0, 0.34, 0));
      g.add(grp);
      // Support trestle legs every ~18 m, skipping any spot inside a haul-road corridor so trucks pass freely underneath
      const nLegs = Math.max(2, Math.ceil(len / 18) + 1);
      for (let li = 0; li < nLegs; li++) {
        const t = li / (nLegs - 1);
        const lx = x1 + (x2 - x1) * t;
        const ly = y1 + (y2 - y1) * t;
        if (ptNearAnyRoad(lx, ly, 7.5)) continue;
        const lz = heightAt(lx, ly);
        const legH = Math.max(2.5, (z1 + (z2 - z1) * t) - lz);
        const leg = new THREE.Mesh(new THREE.BoxGeometry(0.55, legH, 2.2), trussMat);
        leg.position.copy(toV(lx, ly, lz + legH * 0.5));
        leg.rotation.y = yaw;
        g.add(leg);
      }
      // Animated ore lumps riding along the belt
      const nLumps = Math.max(3, Math.min(16, Math.floor(len / 8)));
      const lumps = [];
      for (let ki = 0; ki < nLumps; ki++) {
        const lump = new THREE.Mesh(new THREE.BoxGeometry(1.15, 0.55, 0.95), ORE_LOAD);
        g.add(lump);
        lumps.push({ mesh: lump, phase: ki / nLumps });
      }
      S.conveyorBelts.push({ p1, p2, lumps });
    }
    // ROM Reclaim Hopper & Articulated Front-End Wheel Loader snug against stockpile toe
    const hopGrp = new THREE.Group();
    hopGrp.position.copy(toV(hx, hy, hz));
    // Connected concrete/gravel reclaim pad apron bridging hopper to stockpile base
    const apronMat = new THREE.MeshLambertMaterial({ color: 0x525b66 });
    hopGrp.add(box(14.5, 0.25, 14.5, apronMat, 0, 0.12, 0));
    // 4 steel support columns + flared steel feed bin + grizzly grate
    for (const [cxOff, czOff] of [[-2.7, -2.7], [2.7, -2.7], [-2.7, 2.7], [2.7, 2.7]]) {
      hopGrp.add(box(0.55, 3.0, 0.55, trussMat, cxOff, 1.5, czOff));
    }
    hopGrp.add(box(6.6, 2.6, 0.45, hopperSteelMat, 0, 4.0, -3.1));
    hopGrp.add(box(6.6, 2.6, 0.45, hopperSteelMat, 0, 4.0, 3.1));
    hopGrp.add(box(0.45, 2.6, 6.2, hopperSteelMat, -3.1, 4.0, 0));
    hopGrp.add(box(0.45, 2.6, 6.2, hopperSteelMat, 3.1, 4.0, 0));
    hopGrp.add(box(5.6, 1.3, 5.6, hopperSteelMat, 0, 2.3, 0));
    for (let gi = -2.4; gi <= 2.41; gi += 0.8) {
      hopGrp.add(box(6.2, 0.16, 0.18, grizzlyMat, 0, 5.35, gi));
    }
    const hopOre = new THREE.Mesh(new THREE.BoxGeometry(5.6, 1.7, 5.6), ORE_LOAD);
    hopOre.position.set(0, 4.0, 0);
    hopGrp.add(hopOre);
    g.add(hopGrp);

    // Sloped ore toe talus pile bridging right out of the stockpile slope for the wheel loader to scoop from
    const toeX = pts[0][0] + ox * 0.4;
    const toeY = pts[0][1] + oy * 0.4;
    const toeZ = Math.min(hz, heightAt(toeX, toeY));
    const oreToe = new THREE.Mesh(new THREE.ConeGeometry(7.2, 5.0, 12), ORE_LOAD);
    oreToe.visible = Number(cv.stockpile_t ?? (spObj ? spObj.tonnes : 0)) > 0;
    oreToe.position.copy(toV(toeX, toeY, toeZ + 2.2));
    g.add(oreToe);

    // Loader works cleanly at natural ground level between ore toe and reclaim hopper (sx, sy points from hopper back to ore toe)
    const sx = -ox;
    const sy = -oy;
    const fel = makeWheelLoader();
    const felTag = label(`FEL${cv.id}`);
    felTag.position.set(0, 6.2, 0);
    fel.obj.add(felTag);
    g.add(fel.obj);
    const lSt = S.loaderPhases.get(cv.id) || { phase: 0 };
    S.loaderPhases.set(cv.id, lSt);
    S.loaders.push({
      id: cv.id,
      obj: fel.obj,
      boomPivot: fel.boomPivot,
      bucketPivot: fel.bucketPivot,
      bucketLoad: fel.bucketLoad,
      pourStream: fel.pourStream,
      pourChunks: fel.pourChunks,
      hopOre,
      hx, hy, hz, sx, sy,
      hasOre: Number(cv.stockpile_t ?? (spObj ? spObj.tonnes : 0)) > 0,
      running: String(cv.state || '') === 'running',
      state: lSt,
    });

    const midPt = pts[Math.floor(pts.length / 2)];
    const rateTxt = Number(cv.rate_tph ?? 0) > 0
      ? `${fmt(cv.rate_tph, 1)} t/h · ${fmt(cv.utilization_pct ?? 0, 0)}%`
      : String(cv.state || 'standby').replace(/_/g, ' ');
    const cvTag = label(`Conveyor ${cv.id} (${Math.round(cv.length_m || 0)} m · ${rateTxt})`, 'label label-facility');
    cvTag.position.copy(toV(midPt[0], midPt[1], heightAt(midPt[0], midPt[1]) + 6.0));
    g.add(cvTag);
    S.layoutLabels?.conveyors?.set(cv.id, cvTag.element);
  }

  // Render Twin HDPE Slurry Discharge + Reclaim Water Return Pipelines.
  const slurryPipeMat = new THREE.MeshLambertMaterial({ color: 0xc26d38 });
  const reclaimPipeMat = new THREE.MeshLambertMaterial({ color: 0x38bdf8 });
  const sleeperMat = new THREE.MeshLambertMaterial({ color: 0x475569 });
  for (const pp of layout.pipelines || []) {
    const pts = pp.points || [];
    if (pts.length < 2) continue;
    const elev = 1.05;
    for (let i = 0; i < pts.length - 1; i++) {
      const [x1, y1] = pts[i], [x2, y2] = pts[i + 1];
      const z1 = heightAt(x1, y1) + elev;
      const z2 = heightAt(x2, y2) + elev;
      const p1 = toV(x1, y1, z1), p2 = toV(x2, y2, z2);
      const seg = p2.clone().sub(p1);
      const len = seg.length();
      if (len < 0.2) continue;
      const mid = p1.clone().add(p2).multiplyScalar(0.5);
      const yaw = Math.atan2(-seg.z, seg.x);
      const pitch = Math.asin(Math.max(-1, Math.min(1, seg.y / len)));
      const grp = new THREE.Group();
      grp.position.copy(mid);
      grp.rotation.order = 'YXZ';
      grp.rotation.y = yaw;
      grp.rotation.z = pitch;
      const slCyl = new THREE.Mesh(new THREE.CylinderGeometry(0.42, 0.42, len, 10), slurryPipeMat);
      slCyl.rotation.z = Math.PI / 2;
      slCyl.position.set(0, 0.2, -0.75);
      grp.add(slCyl);
      const rcCyl = new THREE.Mesh(new THREE.CylinderGeometry(0.36, 0.36, len, 10), reclaimPipeMat);
      rcCyl.rotation.z = Math.PI / 2;
      rcCyl.position.set(0, 0.2, 0.75);
      grp.add(rcCyl);
      g.add(grp);
      // Pipe support sleepers every ~14 m
      const nSup = Math.max(2, Math.ceil(len / 14) + 1);
      for (let si = 0; si < nSup; si++) {
        const t = si / (nSup - 1);
        const sx = x1 + (x2 - x1) * t;
        const sy = y1 + (y2 - y1) * t;
        const sz = heightAt(sx, sy);
        const slp = new THREE.Mesh(new THREE.BoxGeometry(0.6, 0.75, 2.4), sleeperMat);
        slp.position.copy(toV(sx, sy, sz + 0.4));
        slp.rotation.y = yaw;
        g.add(slp);
      }
      // Animated directional slurry (Plant->TSF) & reclaim water (TSF->Plant) flow pulses
      const perpX = -Math.sin(yaw), perpZ = -Math.cos(yaw);
      const nPulse = Math.max(2, Math.min(8, Math.floor(len / 12)));
      for (let pi = 0; pi < nPulse; pi++) {
        const sBead = new THREE.Mesh(
          new THREE.SphereGeometry(0.56, 8, 8),
          new THREE.MeshBasicMaterial({ color: 0xf59e0b, transparent: true, opacity: 0.85 })
        );
        g.add(sBead);
        S.flowPulses.push({
          mesh: sBead,
          p1: p1.clone().add(new THREE.Vector3(-perpX * 0.75, 0.45, -perpZ * 0.75)),
          p2: p2.clone().add(new THREE.Vector3(-perpX * 0.75, 0.45, -perpZ * 0.75)),
          phase: pi / nPulse,
          speed: 0.36,
          requirePlant: true,
        });
        const rBead = new THREE.Mesh(
          new THREE.SphereGeometry(0.50, 8, 8),
          new THREE.MeshBasicMaterial({ color: 0x7dd3fc, transparent: true, opacity: 0.85 })
        );
        g.add(rBead);
        S.flowPulses.push({
          mesh: rBead,
          p1: p2.clone().add(new THREE.Vector3(perpX * 0.75, 0.45, perpZ * 0.75)),
          p2: p1.clone().add(new THREE.Vector3(perpX * 0.75, 0.45, perpZ * 0.75)),
          phase: pi / nPulse,
          speed: 0.30,
          requirePlant: true,
        });
      }
    }
    const midPt = pts[Math.floor(pts.length / 2)];
    const ppTag = label(`Slurry/Reclaim Pipe ${pp.id} (${Math.round(pp.length_m || 0)} m)`, 'label label-facility');
    ppTag.position.copy(toV(midPt[0], midPt[1], heightAt(midPt[0], midPt[1]) + 4.0));
    g.add(ppTag);
  }

  // Render Water Management Ponds (HDPE geomembrane liner, freeboard gauge bands, and true volume-scaled water surface)
  const linerWallMat = new THREE.MeshLambertMaterial({ color: 0x334155 });
  const linerFloorMat = new THREE.MeshStandardMaterial({ color: 0x1a2433, roughness: 0.85, metalness: 0.08 });
  const fbWarnMat = new THREE.MeshBasicMaterial({ color: 0xf59e0b });
  const fbCritMat = new THREE.MeshBasicMaterial({ color: 0xef4444 });
  for (const wp of layout.water_ponds || []) {
    if (bpStatusOf(`pond:${wp.id}`) !== 'built') continue;
    const isEvap = wp.kind === 'evap_pond';
    const isSed = wp.kind === 'sediment_pond';
    const col = isEvap ? 0x22d3ee : (isSed ? 0x2dd4bf : 0x0ea5e9);
    g.add(outline(wp.rect, col));
    const [wx, wy, ww, wl] = wp.rect;
    const baseZ = wp.base_elevation_m ?? heightAt(wx + ww / 2, wy + wl / 2);
    const h = Math.max(2.0, wp.depth_m || 5);
    const wallT = 2.6;
    const inW = Math.max(2, ww - wallT);
    const inL = Math.max(2, wl - wallT);
    for (const ey of [wy, wy + wl]) {
      const wall = new THREE.Mesh(new THREE.BoxGeometry(ww + wallT, h, wallT), linerWallMat);
      wall.position.copy(toV(wx + ww / 2, ey, baseZ + h / 2));
      g.add(wall);
    }
    for (const ex of [wx, wx + ww]) {
      const wall = new THREE.Mesh(new THREE.BoxGeometry(wallT, h, wl), linerWallMat);
      wall.position.copy(toV(ex, wy + wl / 2, baseZ + h / 2));
      g.add(wall);
    }
    // Dark HDPE geomembrane basin floor so empty/low ponds visibly look dry/shallow (never falsely brimming cyan!)
    const floor = new THREE.Mesh(new THREE.PlaneGeometry(inW, inL), linerFloorMat);
    floor.rotation.x = -Math.PI / 2;
    floor.position.copy(toV(wx + ww / 2, wy + wl / 2, baseZ + 0.08));
    g.add(floor);
    // Inner-wall freeboard depth reference bands (amber 80% warning, red max operating level)
    const minFb = Math.min(h * 0.35, Number(wp.min_freeboard_m ?? 0.6));
    const critZ = baseZ + Math.max(0.8, h - minFb);
    const warnZ = baseZ + Math.max(0.5, (h - minFb) * 0.80);
    const northInnerY = wy + wl - wallT * 0.52;
    const warnBand = new THREE.Mesh(new THREE.BoxGeometry(inW * 0.98, 0.18, 0.14), fbWarnMat);
    warnBand.position.copy(toV(wx + ww / 2, northInnerY, warnZ));
    g.add(warnBand);
    const critBand = new THREE.Mesh(new THREE.BoxGeometry(inW * 0.98, 0.18, 0.14), fbCritMat);
    critBand.position.copy(toV(wx + ww / 2, northInnerY, critZ));
    g.add(critBand);
    // Phase 11 3D visual cue: glowing emerald dashed Target Depth Setpoint Ring around inner pond walls
    if (wp.target_depth_m != null) {
      const spZ = baseZ + Math.max(0.18, Number(wp.target_depth_m));
      const pIn = wallT * 0.56;
      const spPts = [
        toV(wx + pIn, wy + pIn, spZ), toV(wx + ww - pIn, wy + pIn, spZ),
        toV(wx + ww - pIn, wy + wl - pIn, spZ), toV(wx + pIn, wy + wl - pIn, spZ),
        toV(wx + pIn, wy + pIn, spZ),
      ];
      const spLine = new THREE.Line(
        new THREE.BufferGeometry().setFromPoints(spPts),
        new THREE.LineDashedMaterial({ color: 0x34d399, dashSize: 2.5, gapSize: 1.5 })
      );
      spLine.computeLineDistances();
      g.add(spLine);
    }

    // True volume-scaled water surface: invisible below 5 m3, central sump puddle at <12% fill, rising to walls with real depth
    const vol = Number(wp.volume_m3 || 0);
    const cap = Math.max(100, Number(wp.capacity_m3 || (inW * inL * Math.max(1, h - minFb))));
    const fillFrac = Math.max(0, Math.min(1, vol / cap));
    if (vol >= 5.0) {
      const puddleScale = fillFrac < 0.12 ? (0.28 + (fillFrac / 0.12) * 0.72) : 1.0;
      const waterMat = new THREE.MeshStandardMaterial({
        color: col,
        map: TEX.water,
        roughness: 0.14,
        metalness: 0.14,
        transparent: true,
        opacity: 0.44 + 0.44 * Math.min(1, fillFrac * 3.0),
        side: THREE.DoubleSide,
      });
      const usableH = Math.max(0.5, h - minFb);
      const waterZ = baseZ + 0.14 + usableH * fillFrac;
      const surf = new THREE.Mesh(
        new THREE.PlaneGeometry(inW * puddleScale, inL * puddleScale),
        waterMat
      );
      surf.rotation.x = -Math.PI / 2;
      surf.position.copy(toV(wx + ww / 2, wy + wl / 2, waterZ));
      g.add(surf);
      S.tsfPonds.push({ mesh: surf, baseY: waterZ - S.zRef });
    }
    const pctFill = Math.round(fillFrac * 100);
    const wpTag = label(`${wp.label} ${wp.id} (${pctFill}% · ${fmt(wp.volume_m3)} / ${fmt(wp.capacity_m3)} m³)`, 'label label-facility');
    wpTag.position.copy(toV(wx + ww / 2, wy + wl + 5, baseZ + h + 2.5));
    g.add(wpTag);
    S.layoutLabels?.ponds?.set(wp.id, wpTag.element);
  }

  // Render Diversion & Drainage Open Channels (with animated water-flow chevrons)
  const riprapMat = new THREE.MeshLambertMaterial({ color: 0x64748b });
  const divWaterMat = new THREE.MeshLambertMaterial({ color: 0x7dd3fc });
  const drnWaterMat = new THREE.MeshLambertMaterial({ color: 0x0d9488 });
  for (const ch of layout.channels || []) {
    const pts = ch.points || [];
    if (pts.length < 2) continue;
    const isDiv = ch.kind === 'diversion';
    for (let i = 0; i < pts.length - 1; i++) {
      const [x1, y1] = pts[i], [x2, y2] = pts[i + 1];
      const p1 = toV(x1, y1, heightAt(x1, y1) + 0.35);
      const p2 = toV(x2, y2, heightAt(x2, y2) + 0.35);
      const seg = p2.clone().sub(p1);
      const len = seg.length();
      if (len < 0.2) continue;
      const mid = p1.clone().add(p2).multiplyScalar(0.5);
      const yaw = Math.atan2(-seg.z, seg.x);
      const pitch = Math.asin(Math.max(-1, Math.min(1, seg.y / len)));
      const grp = new THREE.Group();
      grp.position.copy(mid);
      grp.rotation.order = 'YXZ';
      grp.rotation.y = yaw;
      grp.rotation.z = pitch;
      grp.add(box(len, 0.5, 3.2, riprapMat, 0, -0.1, 0));
      grp.add(box(len * 0.99, 0.35, 1.9, isDiv ? divWaterMat : drnWaterMat, 0, 0.12, 0));
      g.add(grp);
      // Animated surface flow ripples along channel
      const nChPulse = Math.max(2, Math.min(8, Math.floor(len / 14)));
      for (let pi = 0; pi < nChPulse; pi++) {
        const rMesh = new THREE.Mesh(
          new THREE.BoxGeometry(1.8, 0.18, 1.25),
          new THREE.MeshBasicMaterial({ color: isDiv ? 0xe0f2fe : 0x5eead4, transparent: true, opacity: 0.72 })
        );
        rMesh.rotation.y = yaw;
        g.add(rMesh);
        S.flowPulses.push({
          mesh: rMesh,
          p1: p1.clone().add(new THREE.Vector3(0, 0.36, 0)),
          p2: p2.clone().add(new THREE.Vector3(0, 0.36, 0)),
          phase: pi / nChPulse,
          speed: 0.24,
          requirePlant: false,
        });
      }
    }
    const midPt = pts[Math.floor(pts.length / 2)];
    const cTag = label(`${isDiv ? 'Diversion' : 'Drainage'} Ch. ${ch.id} (${Math.round(ch.length_m || 0)} m)`, 'label label-facility');
    cTag.position.copy(toV(midPt[0], midPt[1], heightAt(midPt[0], midPt[1]) + 3.2));
    g.add(cTag);
  }

  // Render Pressurized HDPE Water Transfer Pipes (terrain-following with sleepers & animated flow beads)
  const wPipeMat = new THREE.MeshLambertMaterial({ color: 0x0284c7 });
  const wSaddleMat = new THREE.MeshLambertMaterial({ color: 0x334155 });
  for (const wp of layout.water_pipes || []) {
    const pts = wp.points || [];
    if (pts.length < 2) continue;
    const elev = 0.95;
    for (let i = 0; i < pts.length - 1; i++) {
      const [x1, y1] = pts[i], [x2, y2] = pts[i + 1];
      const horiz = Math.hypot(x2 - x1, y2 - y1);
      if (horiz < 0.2) continue;
      // Subdivide every ~5 m so pressurized pipes hug rolling topography without ever clipping underground
      const nSub = Math.max(1, Math.min(24, Math.ceil(horiz / 5.0)));
      const subPts = [];
      for (let s = 0; s <= nSub; s++) {
        const f = s / nSub;
        const sx = x1 + f * (x2 - x1);
        const sy = y1 + f * (y2 - y1);
        // Sample max of local and immediate neighbors so pipe clears pit rim lips cleanly
        const gz = Math.max(
          heightAt(sx, sy),
          heightAt(sx + 0.8, sy),
          heightAt(sx - 0.8, sy),
          heightAt(sx, sy + 0.8),
          heightAt(sx, sy - 0.8),
        );
        subPts.push(toV(sx, sy, gz + elev));
      }
      for (let s = 0; s < nSub; s++) {
        const p1 = subPts[s], p2 = subPts[s + 1];
        const seg = p2.clone().sub(p1);
        const len = seg.length();
        if (len < 0.15) continue;
        const mid = p1.clone().add(p2).multiplyScalar(0.5);
        const yaw = Math.atan2(-seg.z, seg.x);
        const pitch = Math.asin(Math.max(-1, Math.min(1, seg.y / len)));
        const grp = new THREE.Group();
        grp.position.copy(mid);
        grp.rotation.order = 'YXZ';
        grp.rotation.y = yaw;
        grp.rotation.z = pitch;
        const cyl = new THREE.Mesh(new THREE.CylinderGeometry(0.42, 0.42, len + 0.12, 8), wPipeMat);
        cyl.rotation.z = Math.PI / 2;
        grp.add(cyl);
        g.add(grp);
        if (s % 2 === 0) {
          const saddle = new THREE.Mesh(new THREE.BoxGeometry(0.45, 0.95, 0.95), wSaddleMat);
          saddle.position.set(p1.x, p1.y - 0.45, p1.z);
          saddle.rotation.y = yaw;
          g.add(saddle);
        }
        if (s % 2 === 0 || nSub <= 2) {
          const wBead = new THREE.Mesh(
            new THREE.SphereGeometry(0.56, 7, 7),
            new THREE.MeshBasicMaterial({ color: 0x7dd3fc, transparent: true, opacity: 0.90 })
          );
          g.add(wBead);
          S.flowPulses.push({
            mesh: wBead,
            p1: p1.clone().add(new THREE.Vector3(0, 0.22, 0)),
            p2: p2.clone().add(new THREE.Vector3(0, 0.22, 0)),
            phase: (s / Math.max(1, nSub)) % 1.0,
            speed: 0.65,
            requirePlant: false,
          });
        }
      }
    }
    const midPt = pts[Math.floor(pts.length / 2)];
    const pTag = label(`Water Pipe ${wp.id} (${Math.round(wp.length_m || 0)} m)`, 'label label-facility');
    pTag.position.copy(toV(midPt[0], midPt[1], heightAt(midPt[0], midPt[1]) + 3.2));
    g.add(pTag);
  }

  // Render Centrifugal Pump Stations (with live pulsing emerald/amber running-status beacon)
  const pumpBaseMat = new THREE.MeshLambertMaterial({ color: 0x334155 });
  const pumpBodyMat = new THREE.MeshLambertMaterial({ color: 0x0284c7 });
  const pumpTopMat = new THREE.MeshLambertMaterial({ color: 0x38bdf8 });
  for (const pm of layout.pumps || []) {
    if (bpStatusOf(`pump:${pm.id}`) !== 'built') continue;
    const pz = heightAt(pm.x, pm.y);
    const pg = new THREE.Group();
    pg.position.copy(toV(pm.x, pm.y, pz));
    pg.add(box(5.0, 0.8, 4.0, pumpBaseMat, 0, 0.4, 0));
    pg.add(box(3.4, 2.2, 2.6, pumpBodyMat, -0.3, 1.9, 0));
    const motor = new THREE.Mesh(new THREE.CylinderGeometry(0.95, 0.95, 2.2, 12), pumpTopMat);
    motor.rotation.z = Math.PI / 2;
    motor.position.set(1.2, 2.0, 0);
    pg.add(motor);
    // Vertical mast + live pulsing status beacon so students immediately read pump activity
    pg.add(box(0.22, 2.2, 0.22, pumpBaseMat, -1.6, 3.6, 0));
    const bMat = new THREE.MeshStandardMaterial({
      color: 0x34d399, emissive: 0x10b981, emissiveIntensity: 0.8, roughness: 0.3,
    });
    const beacon = new THREE.Mesh(new THREE.SphereGeometry(0.45, 10, 10), bMat);
    beacon.position.set(-1.6, 4.9, 0);
    pg.add(beacon);
    S.pumpBeacons.push({ mesh: beacon, mat: bMat });
    const pmTag = label(`Pump ${pm.id} (${fmt(pm.capacity_m3_day)} m³/d)`, 'label label-facility');
    pmTag.position.set(0, 6.0, 0);
    pg.add(pmTag);
    g.add(pg);
  }

  // Render living model-railroad support operations: Water Truck (WT1) & Blast-Hole Drill Rig (DR1)
  S.waterTruck = null;
  if (roads.length) {
    let bestPts = null;
    let bestLen = 0;
    for (const pts of roads) {
      if (!pts || pts.length < 2) continue;
      let total = 0;
      for (let i = 1; i < pts.length; i++) total += Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
      if (total > bestLen) { bestLen = total; bestPts = pts; }
    }
    if (bestPts && bestLen >= 25) {
      const cum = [0];
      for (let i = 1; i < bestPts.length; i++) {
        cum.push(cum[i - 1] + Math.hypot(bestPts[i][0] - bestPts[i - 1][0], bestPts[i][1] - bestPts[i - 1][1]));
      }
      const wt = makeWaterTruck();
      g.add(wt.obj);
      S.waterTruck = { ...wt, pts: bestPts, cum, totalLen: bestLen, phase: 0.25, dir: 1 };
    }
  }

  S.drillRig = null;
  if (pits.length) {
    const pit0 = pits[0];
    // Never stage blast-hole drill rig during topsoil stripping or Bench 1 free-dig overburden!
    const rockDrillingReady = Boolean(
      pit0.topsoil_stripped &&
      !S.topsoilOpsActive &&
      (Number(pit0.bench ?? 0) >= 1 || Number(S.lastStats?.explosives_kg ?? 0) > 0 || Number(S.lastStats?.blasted_in_place_m3 ?? 0) > 0)
    );
    if (rockDrillingReady) {
      const [px, py, pw, pl] = pit0.rect;
      const lp = pit0.loading_point || [px + pw, py + pl * 0.5];
      // Stage drill rig on the bench corner opposite the haul entrance so it never blocks loading or trucks
      const dxSign = lp[0] > px + pw * 0.5 ? -1 : 1;
      const dySign = lp[1] > py + pl * 0.5 ? -1 : 1;
      const baseX = px + pw * (dxSign < 0 ? 0.26 : 0.74);
      const baseY = py + pl * (dySign < 0 ? 0.28 : 0.72);
      const rig = makeBlastDrillRig();
      g.add(rig.obj);
      const holes = [];
      const collarCones = [];
      const coneGeo = new THREE.ConeGeometry(0.45, 0.85, 7);
      const coneMat = new THREE.MeshLambertMaterial({ color: 0xf97316 });
      for (let r = 0; r < 3; r++) {
        for (let c = 0; c < 3; c++) {
          const hx = baseX + r * 5.0 + (c % 2) * 1.5;
          const hy = baseY + c * 6.0;
          holes.push([hx, hy]);
          const cone = new THREE.Mesh(coneGeo, coneMat);
          cone.position.copy(toV(hx, hy, heightAt(hx, hy) + 0.42));
          cone.visible = false;
          g.add(cone);
          collarCones.push(cone);
        }
      }
      S.drillRig = { ...rig, holes, collarCones, phase: 0, holeIdx: 0 };
    }
  }

  // Render miniature model-railroad site support infrastructure (dispatch shack, fuel bay, substation, roadside posts)
  buildSiteSupportProps(g, layout, roads);

  // Enable crisp real-time PBR shadows on major solid structures (skip sub-2m micro-props & flat strips to save ~100+ shadow-pass draw calls on laptop GPUs!)
  g.traverse((o) => {
    if (!o.isMesh) return;
    o.receiveShadow = true;
    const isFlatGround = o.geometry && (o.geometry.type === 'PlaneGeometry' || o.geometry.type === 'CircleGeometry');
    const isTransparent = o.material && o.material.transparent;
    if (!isFlatGround && !isTransparent && o.geometry) {
      if (!o.geometry.boundingSphere) o.geometry.computeBoundingSphere();
      if ((o.geometry.boundingSphere?.radius ?? 0) >= 2.2) o.castShadow = true;
    }
  });

  scene.add(g);
  S.layout = g;
  if (S.terrain && (S.orePadRects.length || S.pafPadRects.length || S.topsoilPadRects.length)) {
    const col = S.terrain.geometry.attributes.color.array;
    let touched = false;
    for (const [x, y, w, l] of [...S.orePadRects, ...S.pafPadRects, ...S.topsoilPadRects]) {
      const i0 = Math.max(0, Math.floor(x / S.cell));
      const i1 = Math.min(S.nx - 1, Math.ceil((x + w) / S.cell));
      const j0 = Math.max(0, Math.floor(y / S.cell));
      const j1 = Math.min(S.ny - 1, Math.ceil((y + l) / S.cell));
      for (let j = j0; j <= j1; j++) {
        for (let i = i0; i <= i1; i++) {
          const k = j * S.nx + i;
          if (S.heights[k] - S.original[k] > 0.05) {
            colourVertex(k, col);
            touched = true;
          }
        }
      }
    }
    if (touched) S.terrain.geometry.attributes.color.needsUpdate = true;
  }
}

function updateDrillholes(drillholes) {
  const list = Array.isArray(drillholes) ? drillholes : [];
  if (!S.heights) return;
  const curZs = S.showDrillholes && list.length
    ? list.map((dh) => Math.round(heightAt(dh.x, dh.y) * 2)).join(',')
    : '';
  const key = S.showDrillholes ? `${S.cutoffGrade}:${curZs}:${JSON.stringify(list)}` : 'hidden';
  if (key === S.drillholesKey) return;
  S.drillholesKey = key;
  removeGroup(S.drillholesGroup);
  S.drillholesGroup = null;
  if (!S.showDrillholes || !list.length) return;

  const g = new THREE.Group();
  const cutoff = S.cutoffGrade;
  for (const dh of list) {
    const curZ = heightAt(dh.x, dh.y);
    const collarZ = dh.collar_z != null ? Number(dh.collar_z) : curZ;
    const intervals = Array.isArray(dh.intervals) && dh.intervals.length
      ? dh.intervals
      : [{ from_m: 0, to_m: dh.depth_m || 50, grade_gt: dh.max_grade_gt || 0 }];

    // True-depth downward borehole starting at collar elevation (trimmed at current pit/terrain grade)
    for (const iv of intervals) {
      const topZ = Math.min(collarZ - Number(iv.from_m || 0), curZ);
      const botZ = collarZ - Number(iv.to_m || 0);
      const segH = topZ - botZ;
      if (segH <= 0.05) continue; // interval already excavated above current pit bench
      const zMid = (topZ + botZ) * 0.5;
      const gr = Number(iv.grade_gt || 0);
      let hex = 0x6b7c74;
      if (gr >= 3.0) hex = 0xff8f00;
      else if (gr >= 2.0) hex = 0xffd700;
      else if (gr >= cutoff) hex = 0xf59e0b;
      const seg = new THREE.Mesh(
        new THREE.CylinderGeometry(0.85, 0.85, segH, 8),
        new THREE.MeshLambertMaterial({ color: hex })
      );
      seg.position.copy(toV(dh.x, dh.y, zMid));
      g.add(seg);
    }

    // Flush survey collar marker right at grade (never sticking up above terrain/pit)
    const isHit = Number(dh.ore_metres || 0) > 0;
    const capHex = dh.max_grade_gt >= 2.0 ? 0xffd700 : (isHit ? 0xf59e0b : 0x8ea097);
    const collar = new THREE.Mesh(
      new THREE.CylinderGeometry(1.35, 1.55, 0.45, 12),
      new THREE.MeshLambertMaterial({ color: capHex })
    );
    collar.position.copy(toV(dh.x, dh.y, curZ + 0.22));
    g.add(collar);

    const unit = dh.unit || S.gradeUnit || 'g/t';
    const pafNote = dh.has_paf ? ' [PAF]' : '';
    const txt = isHit
      ? `DH${dh.id}: ${Number(dh.max_grade_gt).toFixed(1)} ${unit} (${Number(dh.ore_metres).toFixed(0)} m ore)${pafNote}`
      : `DH${dh.id}: barren (${Number(dh.max_grade_gt).toFixed(2)} ${unit})${pafNote}`;
    const tag = label(txt, isHit ? 'label label-ore' : 'label label-dh');
    tag.position.copy(toV(dh.x, dh.y, curZ + 2.2));
    g.add(tag);
  }
  scene.add(g);
  S.drillholesGroup = g;
}

// ---------------------------------------------------------------- subsurface 3D orebody
const SUB_DOMAIN_HEX = [0xa8a29e, 0xf59e0b, 0x14b8a6, 0xa855f7];
const SUB_GRADE_STOPS = [
  [0.0, [0.18, 0.83, 0.75]],   // teal (cutoff)
  [0.33, [0.98, 0.80, 0.08]],  // gold yellow
  [0.66, [0.98, 0.45, 0.09]],  // vivid orange
  [1.0, [0.94, 0.25, 0.30]],   // crimson bonanza core
];

function applyTerrainSubsurfaceStyle() {
  const open = S.sub.open;
  controls.maxPolarAngle = open ? (Math.PI - 0.05) : (Math.PI / 2 - 0.03);
  if (S.dioramaPlinth) S.dioramaPlinth.visible = !open;
  if (!S.terrain) return;
  const mat = S.terrain.material;
  const op = open ? S.sub.groundOpacity : 1.0;
  mat.transparent = open && op < 0.99;
  mat.opacity = op;
  mat.wireframe = open && S.sub.wireframe;
  mat.side = open ? THREE.DoubleSide : THREE.FrontSide;
  mat.depthWrite = !(open && op < 0.99);
  mat.needsUpdate = true;
}

function updateSubsurfaceClipPlanes() {
  const d = S.sub.data;
  const zTop = d ? d.ground_elevation_m : S.zRef;
  const zRef = d ? d.z_ref : S.zRef;
  S.sub.planes[0].set(new THREE.Vector3(-1, 0, 0), S.sub.sliceX + 0.05);
  S.sub.planes[1].set(new THREE.Vector3(0, 0, 1), S.sub.sliceY + 0.05);
  const zBuf = S.sub.sliceZ <= 0.01 ? 8.0 : 0.05;
  S.sub.planes[2].set(new THREE.Vector3(0, -1, 0), (zTop - zRef) - S.sub.sliceZ + zBuf);
}

function gradeToColor(val, minG, maxG, out) {
  const span = Math.max(maxG - minG, 1e-6);
  const t = Math.min(1, Math.max(0, (val - minG) / span));
  for (let i = 0; i < SUB_GRADE_STOPS.length - 1; i++) {
    const [t0, c0] = SUB_GRADE_STOPS[i];
    const [t1, c1] = SUB_GRADE_STOPS[i + 1];
    if (t <= t1 || i === SUB_GRADE_STOPS.length - 2) {
      const f = (t - t0) / Math.max(t1 - t0, 1e-6);
      out.setRGB(
        c0[0] + (c1[0] - c0[0]) * f,
        c0[1] + (c1[1] - c0[1]) * f,
        c0[2] + (c1[2] - c0[2]) * f
      );
      return out;
    }
  }
  return out.setRGB(0.94, 0.25, 0.30);
}

function sampleTrilinear(grades, nx, ny, nz, fx, fy, fz) {
  const x0 = Math.floor(fx), y0 = Math.floor(fy), z0 = Math.floor(fz);
  const tx = fx - x0, ty = fy - y0, tz = fz - z0;
  const ix0 = Math.min(Math.max(x0, 0), nx - 1);
  const ix1 = Math.min(Math.max(x0 + 1, 0), nx - 1);
  const iy0 = Math.min(Math.max(y0, 0), ny - 1);
  const iy1 = Math.min(Math.max(y0 + 1, 0), ny - 1);
  const iz0 = Math.min(Math.max(z0, 0), nz - 1);
  const iz1 = Math.min(Math.max(z0 + 1, 0), nz - 1);
  const strideZ = ny * nx;
  const g000 = grades[iz0 * strideZ + iy0 * nx + ix0];
  const g100 = grades[iz0 * strideZ + iy0 * nx + ix1];
  const g010 = grades[iz0 * strideZ + iy1 * nx + ix0];
  const g110 = grades[iz0 * strideZ + iy1 * nx + ix1];
  const g001 = grades[iz1 * strideZ + iy0 * nx + ix0];
  const g101 = grades[iz1 * strideZ + iy0 * nx + ix1];
  const g011 = grades[iz1 * strideZ + iy1 * nx + ix0];
  const g111 = grades[iz1 * strideZ + iy1 * nx + ix1];
  const c00 = g000 + (g100 - g000) * tx;
  const c10 = g010 + (g110 - g010) * tx;
  const c01 = g001 + (g101 - g001) * tx;
  const c11 = g011 + (g111 - g011) * tx;
  const c0 = c00 + (c10 - c00) * ty;
  const c1 = c01 + (c11 - c01) * ty;
  return c0 + (c1 - c0) * tz;
}

function buildMarchingCubesShell(data, isolationVal, colorHex, opacity, planes) {
  const res = 40;
  const mat = new THREE.MeshPhongMaterial({
    color: colorHex,
    shininess: 35,
    transparent: opacity < 0.99,
    opacity,
    side: THREE.DoubleSide,
    depthWrite: opacity >= 0.8,
    clippingPlanes: planes,
  });
  const mc = new MarchingCubes(res, mat, false, false, 70000);
  mc.isolation = isolationVal;
  mc.field.fill(0);

  const { grades, nx, ny, nz, width_m: W, length_m: L, max_depth_m: D, ground_elevation_m: zTop, z_ref: zRef } = data;
  const inner = res - 3;
  const size2 = res * res;
  for (let gz = 1; gz < res - 1; gz++) {
    const v = (gz - 1) / inner;         // 0 at north (Z = -L, y = L), 1 at south (Z = 0, y = 0)
    const fy = (1 - v) * ny - 0.5;
    const zOff = gz * size2;
    for (let gy = 1; gy < res - 1; gy++) {
      const w = (gy - 1) / inner;       // 0 at bottom (depth = D), 1 at surface (depth = 0)
      const fz = (1 - w) * nz - 0.5;
      const yOff = zOff + gy * res;
      for (let gx = 1; gx < res - 1; gx++) {
        const u = (gx - 1) / inner;     // 0 at west (x = 0), 1 at east (x = W)
        const fx = u * nx - 0.5;
        mc.field[yOff + gx] = sampleTrilinear(grades, nx, ny, nz, fx, fy, fz);
      }
    }
  }

  // Exact mapping of MarchingCubes interior indices [1 .. res-2] onto mine bounds [0,W] x [zTop-D,zTop] x [-L,0]
  const cLocal = -1 / res;
  const sLocal = 2 - 6 / res;
  mc.scale.set(W / sLocal, D / sLocal, L / sLocal);
  mc.position.set(
    W * 0.5 - cLocal * (W / sLocal),
    (zTop - zRef - D * 0.5) - cLocal * (D / sLocal),
    -L * 0.5 - cLocal * (L / sLocal)
  );
  mc.update();
  return mc;
}

function buildSubsurfaceBlocks(data, cutoff, colorBy, planes) {
  const { grades, domains, flags, nx, ny, nz, block_xy: bxy, block_z: bz, ground_elevation_m: zTop, z_ref: zRef } = data;
  const strideZ = ny * nx;
  const total = grades.length;

  // First pass: count matching blocks so we can allocate an exact InstancedMesh (capped for WebGL smoothness)
  let matchCount = 0;
  for (let idx = 0; idx < total; idx++) {
    if (grades[idx] >= cutoff - 1e-6 && (flags[idx] & 4)) matchCount++;
  }
  if (!matchCount) return null;

  const MAX_INST = 24000;
  const step = matchCount > MAX_INST ? Math.ceil(matchCount / MAX_INST) : 1;
  const renderCount = Math.ceil(matchCount / step);

  const geo = new THREE.BoxGeometry(bxy * 0.94, bz * 0.94, bxy * 0.94);
  const mat = new THREE.MeshLambertMaterial({
    color: 0xffffff,
    clippingPlanes: planes,
  });
  const mesh = new THREE.InstancedMesh(geo, mat, renderCount);
  const dummy = new THREE.Matrix4();
  const color = new THREE.Color();
  const maxG = Math.max(data.max_grade, cutoff + 0.1);

  let seen = 0;
  let outIdx = 0;
  for (let kz = 0; kz < nz; kz++) {
    const wy = (zTop - (kz + 0.5) * bz) - zRef;
    const zOff = kz * strideZ;
    for (let jy = 0; jy < ny; jy++) {
      const wz = -((jy + 0.5) * bxy);
      const yOff = zOff + jy * nx;
      for (let ix = 0; ix < nx; ix++) {
        const idx = yOff + ix;
        const g = grades[idx];
        if (g < cutoff - 1e-6 || !(flags[idx] & 4)) continue;
        if (seen++ % step !== 0) continue;
        if (outIdx >= renderCount) break;
        const wx = (ix + 0.5) * bxy;
        dummy.makeTranslation(wx, wy, wz);
        mesh.setMatrixAt(outIdx, dummy);
        if (colorBy === 'domain') {
          color.setHex(SUB_DOMAIN_HEX[domains[idx]] ?? 0xa8a29e);
        } else if (colorBy === 'paf') {
          color.setHex((flags[idx] & 2) ? 0xc026d3 : 0x22c55e);
        } else {
          gradeToColor(g, cutoff, maxG, color);
        }
        mesh.setColorAt(outIdx, color);
        outIdx++;
      }
    }
  }
  mesh.count = outIdx;
  mesh.instanceMatrix.needsUpdate = true;
  if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
  return mesh;
}

function buildSubsurfaceBoxAndTraces(data, colorBy, cutoff, planes) {
  const g = new THREE.Group();
  const { width_m: W, length_m: L, max_depth_m: D, ground_elevation_m: zTop, z_ref: zRef } = data;
  const yTop = zTop - zRef;
  const yBot = yTop - D;

  // Subsurface depth wireframe bounding box (dispose temp BoxGeometry immediately)
  const subTmpBox = new THREE.BoxGeometry(W, D, L);
  const boxGeo = new THREE.EdgesGeometry(subTmpBox);
  subTmpBox.dispose();
  const boxMat = new THREE.LineBasicMaterial({ color: 0x64748b, transparent: true, opacity: 0.45 });
  const box = new THREE.LineSegments(boxGeo, boxMat);
  box.position.set(W / 2, (yTop + yBot) / 2, -L / 2);
  g.add(box);

  // Depth ticks along SW corner vertical edge
  for (let d = 25; d <= D; d += 25) {
    const tick = label(`-${d} m`, 'label label-dh');
    tick.position.set(-8, yTop - d, 4);
    g.add(tick);
  }

  // True-depth downhole drillhole traces extending straight down into the orebody
  const drillholes = S.lastLayout?.drillholes || [];
  if (S.sub.showTraces && drillholes.length) {
    const maxG = Math.max(data.max_grade, cutoff + 0.1);
    const col = new THREE.Color();
    const domMap = { overburden: 0, oxide: 1, transition: 2, sulfide: 3 };
    for (const dh of drillholes) {
      const intervals = Array.isArray(dh.intervals) ? dh.intervals : [];
      const collarZ = Number(dh.collar_z ?? zTop);
      for (const iv of intervals) {
        const len = Math.max(0.2, Number(iv.to_m) - Number(iv.from_m));
        const zMid = collarZ - 0.5 * (Number(iv.from_m) + Number(iv.to_m));
        const gr = Number(iv.grade_gt || 0);
        const isOre = gr >= cutoff - 1e-6;
        if (colorBy === 'domain') {
          col.setHex(SUB_DOMAIN_HEX[domMap[iv.domain] ?? 0]);
        } else if (colorBy === 'paf') {
          col.setHex(iv.paf ? 0xc026d3 : 0x22c55e);
        } else if (isOre) {
          gradeToColor(gr, cutoff, maxG, col);
        } else {
          col.setHex(0x64748b);
        }
        const radius = isOre ? 1.35 : 0.65;
        const seg = new THREE.Mesh(
          new THREE.CylinderGeometry(radius, radius, len, 8),
          new THREE.MeshLambertMaterial({ color: col.getHex(), clippingPlanes: planes })
        );
        seg.position.copy(toV(dh.x, dh.y, zMid));
        g.add(seg);
      }
    }
  }
  return g;
}

function updateSubsurfaceLegend(data, cutoff, colorBy) {
  const el = $('sub-legend');
  if (!el || !data) return;
  if (colorBy === 'domain') {
    el.innerHTML = '<div class="legend-swatches">' +
      '<span class="legend-swatch"><span class="legend-dot" style="background:#a8a29e"></span>Overburden</span>' +
      '<span class="legend-swatch"><span class="legend-dot" style="background:#f59e0b"></span>Oxide</span>' +
      '<span class="legend-swatch"><span class="legend-dot" style="background:#14b8a6"></span>Transition</span>' +
      '<span class="legend-swatch"><span class="legend-dot" style="background:#a855f7"></span>Sulfide</span>' +
      '</div>';
  } else if (colorBy === 'paf') {
    el.innerHTML = '<div class="legend-swatches">' +
      '<span class="legend-swatch"><span class="legend-dot" style="background:#22c55e"></span>NAF (non-acid)</span>' +
      '<span class="legend-swatch"><span class="legend-dot" style="background:#c026d3"></span>PAF (sulfide ARD)</span>' +
      '</div>';
  } else {
    const unit = data.unit || 'g/t';
    const mid = (cutoff + data.max_grade) * 0.5;
    el.innerHTML = `<div class="legend-bar"></div><div class="legend-ticks">` +
      `<span>${cutoff.toFixed(2)} ${unit}</span>` +
      `<span>${mid.toFixed(2)}</span>` +
      `<span>${data.max_grade.toFixed(2)}</span></div>`;
  }
}

function updateSubsurfaceSummary(data, cutoff) {
  if (!data) return;
  const { grades, flags, block_tonnes: bt, primary_element: pe, deposit } = data;
  const minH = Number(data.min_holes_for_3d || S.sub.minHoles || 4);
  const nHoles = Number(data.drillhole_count || 0);
  const isReady = Boolean(data.ready);

  const clsEl = $('sub-class-label');
  const badgeEl = $('sub-holes-badge');
  const barEl = $('sub-holes-bar');
  if (clsEl) clsEl.textContent = data.resource_class || (isReady ? 'Inferred' : 'Insufficient data');
  if (badgeEl) {
    badgeEl.textContent = data.source === 'true'
      ? 'True deposit'
      : `${nHoles} / ${minH} holes`;
  }
  if (barEl) {
    const pct = data.source === 'true' ? 100 : Math.min(100, (nHoles / Math.max(1, minH)) * 100);
    barEl.style.width = `${pct}%`;
  }

  let blocks = 0;
  let gradeSum = 0;
  let pafBlocks = 0;
  if (isReady) {
    for (let i = 0; i < grades.length; i++) {
      const g = grades[i];
      if (g >= cutoff - 1e-6 && (flags[i] & 4)) {
        blocks++;
        gradeSum += g;
        if (flags[i] & 2) pafBlocks++;
      }
    }
  }
  const tonnes = blocks * bt;
  const avg = blocks > 0 ? gradeSum / blocks : 0;
  const pafPct = blocks > 0 ? (100 * pafBlocks / blocks) : 0;
  let metalTxt = '–';
  if (blocks > 0) {
    if (pe === 'Au') {
      const oz = (tonnes * avg) / 31.1034768;
      metalTxt = `${fmt(oz, 0)} ${deposit === 'gold' ? 'oz Au' : 'oz AuEq'}`;
    } else if (pe === 'Cu') {
      metalTxt = `${fmt(tonnes * avg / 100, 0)} t Cu`;
    } else {
      metalTxt = `${fmt(tonnes * avg / 100, 0)} t Fe`;
    }
  }
  const dec = pe === 'Fe' ? 1 : 2;
  $('sub-tonnes').textContent = isReady ? (blocks ? `${fmt(tonnes)} t (${fmt(blocks)} blk)` : '0 t') : 'Needs drilling';
  $('sub-grade').textContent = isReady && blocks ? `${avg.toFixed(dec)} ${data.unit}` : '–';
  $('sub-metal').textContent = isReady ? metalTxt : '–';
  $('sub-paf').textContent = isReady && blocks ? `${pafPct.toFixed(0)}%` : '–';

  const note = $('sub-note');
  if (note) {
    if (data.source === 'drilled' && !isReady) {
      const need = Math.max(1, minH - nHoles);
      note.textContent = `Drill ${need} more exploration hole${need === 1 ? '' : 's'} (${nHoles}/${minH}) to triangulate and interpolate the 3D orebody model. Your downhole drill traces & strata are visible underground.`;
    } else if (data.source === 'drilled') {
      note.textContent = `3D IDW model built strictly from your ${nHoles} drillholes (${data.resource_class}). Drill infill holes to tighten the grade shells, or open Core Log to inspect rock strata.`;
    } else {
      note.textContent = `Spoiler view: actual ${data.deposit_label} deposit (${data.nx}×${data.ny}×${data.nz}). Uncheck spoiler to return to your drillhole-interpolated 3D model.`;
    }
  }
}

function clearSubsurfaceMeshes() {
  if (S.sub.group) {
    removeGroup(S.sub.group);
    S.sub.group = null;
  }
}

function rebuildSubsurfaceMeshes() {
  clearSubsurfaceMeshes();
  if (!S.sub.open || !S.sub.data) return;
  const d = S.sub.data;
  const cutoff = S.sub.cutoff != null ? S.sub.cutoff : d.cutoff;
  updateSubsurfaceClipPlanes();

  const g = new THREE.Group();
  const mode = S.sub.mode;
  const colorBy = S.sub.colorBy;
  const planes = S.sub.planes;

  const shellHue = d.deposit === 'copper'
    ? [0x2dd4bf, 0x0ea5e9]
    : (d.deposit === 'iron' ? [0xf97316, 0xdc2626] : [0xfacc15, 0xf97316]);

  // Only render the 3D interpolated orebody once enough holes are drilled (or in spoiler mode)
  if (d.ready) {
    const iso = cutoff > 0 ? cutoff : Math.max(0.01, d.cutoff * 0.25);
    if (mode === 'shell' || mode === 'shell_blocks') {
      const outerOp = mode === 'shell' ? 0.38 : 0.22;
      g.add(buildMarchingCubesShell(d, iso, shellHue[0], outerOp, planes));
      if (mode === 'shell') {
        const highIso = iso + 0.45 * Math.max(d.max_grade - iso, 0.1);
        if (highIso < d.max_grade * 0.98) {
          g.add(buildMarchingCubesShell(d, highIso, shellHue[1], 0.86, planes));
        }
      }
    }
    if (mode === 'blocks' || mode === 'shell_blocks') {
      const blocksMesh = buildSubsurfaceBlocks(d, cutoff, colorBy, planes);
      if (blocksMesh) g.add(blocksMesh);
    }
  }
  g.add(buildSubsurfaceBoxAndTraces(d, colorBy, cutoff, planes));

  scene.add(g);
  S.sub.group = g;
  updateSubsurfaceLegend(d, cutoff, colorBy);
  updateSubsurfaceSummary(d, cutoff);
}

// ---------------------------------------------------------------- geological core log & strata viewer
function escHtml(str) {
  return String(str ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

function setCoreLogOpen(open) {
  S.coreLogOpen = Boolean(open);
  const panel = $('corelog-panel');
  const btn = $('btn-corelog');
  if (panel) {
    panel.hidden = !S.coreLogOpen;
    if (S.coreLogOpen) setPanelCollapsed(panel, false);
  }
  if (btn) btn.classList.toggle('active', S.coreLogOpen);
  if (S.coreLogOpen) renderCoreLog();
}

function buildGeologistNotes(dh, cutoff) {
  const intervals = Array.isArray(dh.intervals) ? dh.intervals : [];
  const strata = Array.isArray(dh.strata) ? dh.strata : [];
  const notes = [];

  const sulf = strata.find((s) => s.domain === 'sulfide');
  const ox = strata.find((s) => s.domain === 'oxide');
  if (ox && sulf) {
    notes.push(`Weathering contact: oxidized rock down to ${ox.to_m} m; fresh sulfide bedrock starts at ${sulf.from_m} m.`);
  } else if (sulf) {
    notes.push(`Fresh sulfide bedrock encountered from ${sulf.from_m} m to ${sulf.to_m} m.`);
  }

  const oreIvs = intervals.filter((iv) => Number(iv.grade_gt || 0) >= cutoff - 1e-6);
  const haloIvs = intervals.filter((iv) => Number(iv.grade_gt || 0) >= cutoff * 0.45 && Number(iv.grade_gt || 0) < cutoff);
  if (oreIvs.length) {
    const oreDoms = [...new Set(oreIvs.map((iv) => iv.domain))];
    const procHint = S.deposit === 'iron'
      ? 'Beneficiation crush-screen feed.'
      : (oreDoms.includes('sulfide')
        ? (S.deposit === 'gold' ? 'CIL gold mill recommended for fresh sulfide ore.' : 'Flotation concentrator recommended for sulfide ore.')
        : 'Oxide ore is amenable to low-cost Heap Leach or CIL.');
    notes.push(`Ore intercept (${Number(dh.ore_metres || 0).toFixed(0)} m in ${oreDoms.join('/')}). ${procHint}`);
  } else if (haloIvs.length) {
    notes.push('Alteration halo detected (weakly elevated grade below cutoff) — drill step-out holes nearby to vector into the orebody core.');
  } else {
    notes.push('Barren host rock throughout this hole — step out across the map to locate mineralized zones.');
  }

  if (dh.has_paf) {
    notes.push('PAF sulfide rock present: plan an engineered PAF Dump + ARD lime treatment if mining into the sulfide horizon.');
  } else {
    notes.push('All intersected rock is NAF (Non-Acid Forming).');
  }
  return notes.join(' ');
}

function renderCoreLog() {
  const list = Array.isArray(S.lastLayout?.drillholes) ? S.lastLayout.drillholes : [];
  const minH = Number(S.sub.minHoles || 4);
  const n = list.length;

  const btnCore = $('btn-corelog');
  if (btnCore) btnCore.textContent = n ? `Core Log (${n})` : 'Core Log';
  const btnSub = $('btn-subsurface');
  if (btnSub) btnSub.textContent = n >= minH ? 'Subsurface 3D' : `Subsurface 3D (${n}/${minH})`;

  const progTxt = $('core-progress-txt');
  const progBar = $('core-progress-bar');
  if (progTxt) progTxt.textContent = n >= minH ? `${n} holes (3D ready)` : `${n} / ${minH} holes`;
  if (progBar) progBar.style.width = `${Math.min(100, (n / Math.max(1, minH)) * 100)}%`;

  const sel = $('sel-core-hole');
  if (!sel) return;
  if (!n) {
    sel.innerHTML = '<option value="">No holes drilled yet</option>';
    if ($('core-meta')) $('core-meta').textContent = 'Use the Drill or Drill Grid tool on the left to log rock strata and assays.';
    if ($('core-strata-layers')) $('core-strata-layers').innerHTML = '';
    if ($('core-intervals')) $('core-intervals').innerHTML = '';
    if ($('core-notes')) $('core-notes').textContent = `Geologists combine assays and rock strata from at least ${minH} exploration holes to construct a 3D orebody model.`;
    return;
  }

  // Auto-select latest hole whenever a new hole is drilled
  if (n !== S.coreLogCount || !list.some((d) => d.id === S.selectedHoleId)) {
    S.selectedHoleId = list[list.length - 1].id;
    S.coreLogCount = n;
  }

  sel.innerHTML = list.map((d) => {
    const hit = Number(d.ore_metres || 0) > 0 ? '★ ' : '';
    const paf = d.has_paf ? ' [PAF]' : '';
    return `<option value="${d.id}">${hit}DH${d.id} (${d.x.toFixed(0)}, ${d.y.toFixed(0)}) · peak ${Number(d.max_grade_gt).toFixed(2)} ${d.unit}${paf}</option>`;
  }).join('');
  sel.value = String(S.selectedHoleId);

  const dh = list.find((d) => d.id === S.selectedHoleId) || list[list.length - 1];
  const cutoff = S.cutoffGrade;
  const dec = dh.primary_element === 'Fe' ? 1 : 2;
  if ($('core-meta')) {
    $('core-meta').innerHTML =
      `Collar <b>(${dh.x.toFixed(1)}, ${dh.y.toFixed(1)})</b>, elev <b>${dh.collar_z.toFixed(1)} m</b>, depth <b>${dh.depth_m.toFixed(0)} m</b> · ` +
      `Ore: <b>${Number(dh.ore_metres || 0).toFixed(0)} m</b> (cutoff ${cutoff.toFixed(dec)} ${escHtml(dh.unit)})`;
  }

  const strata = Array.isArray(dh.strata) ? dh.strata : [];
  const layersEl = $('core-strata-layers');
  if (layersEl) {
    layersEl.innerHTML = strata.map((s) =>
      `<div class="core-layer dom-${escHtml(s.domain)}">` +
      `<span class="core-layer-depth">${Number(s.from_m).toFixed(0)}–${Number(s.to_m).toFixed(0)} m</span>` +
      `<span class="core-layer-name">${escHtml(s.lithology)}</span>` +
      `<span class="geochem-tag ${s.paf ? 'geochem-PAF' : 'geochem-NAF'}">${s.paf ? 'PAF' : 'NAF'}</span>` +
      `</div>`
    ).join('');
  }

  const intervals = Array.isArray(dh.intervals) ? dh.intervals : [];
  const maxBar = Math.max(cutoff * 2.5, Number(dh.max_grade_gt || 0), 0.1);
  const ivEl = $('core-intervals');
  if (ivEl) {
    ivEl.innerHTML = intervals.map((iv) => {
      const g = Number(iv.grade_gt || 0);
      const isOre = g >= cutoff - 1e-6;
      const pct = Math.min(100, Math.max(2, (g / maxBar) * 100));
      const code = iv.rock_code || String(iv.domain || 'OVB').slice(0, 3).toUpperCase();
      const tip = `${iv.lithology || iv.domain} — ${iv.texture || ''} (${iv.alteration || ''})`;
      const rqd = iv.rqd_pct != null ? `RQD ${iv.rqd_pct}%` : '';
      return `<div class="core-iv ${isOre ? 'is-ore' : ''}" title="${escHtml(tip)}">` +
        `<span class="core-iv-depth">${Number(iv.from_m).toFixed(0)}–${Number(iv.to_m).toFixed(0)}m</span>` +
        `<span class="rock-badge rock-${escHtml(code)}">${escHtml(code)}</span>` +
        `<span class="core-grade-wrap"><span class="core-grade-bar-bg"><span class="core-grade-bar" style="width:${pct.toFixed(0)}%"></span></span>` +
        `<span class="core-grade-num">${g.toFixed(dec)}</span></span>` +
        `<span class="core-rqd">${escHtml(rqd)}</span>` +
        `<span class="geochem-tag ${iv.paf ? 'geochem-PAF' : 'geochem-NAF'}">${iv.paf ? 'PAF' : 'NAF'}</span>` +
        `</div>`;
    }).join('');
  }

  if ($('core-notes')) {
    $('core-notes').textContent = buildGeologistNotes(dh, cutoff);
  }
}

async function fetchSubsurfaceOrebody({ preserveCutoff = false } = {}) {
  if (!S.sub.open || S.sub.fetching) return;
  S.sub.fetching = true;
  try {
    const qs = new URLSearchParams({
      source: S.sub.source,
      include_mined: S.sub.includeMined ? '1' : '0',
    });
    const r = await fetch(`/api/orebody?${qs.toString()}`);
    if (!r.ok) throw new Error(`/api/orebody: HTTP ${r.status}`);
    const payload = await r.json();
    payload.grades = decodeFloat32(payload.grade_b64);
    payload.domains = decodeUint8(payload.domain_b64);
    payload.flags = decodeUint8(payload.flags_b64);
    S.sub.data = payload;
    S.sub.lastDrillCount = payload.drillhole_count;
    if (payload.min_holes_for_3d) S.sub.minHoles = Number(payload.min_holes_for_3d);

    // Configure slider ranges for the active deposit & map bounds
    const maxG = Math.max(payload.max_grade, payload.cutoff * 1.5, 0.5);
    const step = maxG >= 20 ? 1.0 : (maxG >= 2 ? 0.05 : 0.02);
    const rngCo = $('rng-sub-cutoff');
    if (rngCo) {
      rngCo.min = '0';
      rngCo.max = maxG.toFixed(2);
      rngCo.step = String(step);
    }
    if (!preserveCutoff || S.sub.cutoff == null || S.sub.cutoff > maxG) {
      S.sub.cutoff = payload.cutoff;
    }
    if (rngCo) rngCo.value = String(S.sub.cutoff);
    const valCo = $('val-sub-cutoff');
    if (valCo) valCo.textContent = `${Number(S.sub.cutoff).toFixed(payload.primary_element === 'Fe' ? 1 : 2)} ${payload.unit}`;

    const rngX = $('rng-sub-slice-x');
    const rngY = $('rng-sub-slice-y');
    const rngZ = $('rng-sub-slice-z');
    if (rngX) { rngX.max = String(payload.width_m); if (S.sub.sliceX > payload.width_m) S.sub.sliceX = payload.width_m; rngX.value = String(S.sub.sliceX); }
    if (rngY) { rngY.max = String(payload.length_m); if (S.sub.sliceY > payload.length_m) S.sub.sliceY = payload.length_m; rngY.value = String(S.sub.sliceY); }
    if (rngZ) { rngZ.max = String(Math.max(5, payload.max_depth_m - 5)); rngZ.value = String(S.sub.sliceZ); }

    rebuildSubsurfaceMeshes();
  } catch (e) {
    log(`Subsurface load failed: ${e.message}`);
  } finally {
    S.sub.fetching = false;
  }
}

function setSubsurfaceOpen(open) {
  S.sub.open = Boolean(open);
  const panel = $('subsurface-panel');
  const btn = $('btn-subsurface');
  if (panel) {
    panel.hidden = !S.sub.open;
    if (S.sub.open) setPanelCollapsed(panel, false);
  }
  if (btn) btn.classList.toggle('active', S.sub.open);
  applyTerrainSubsurfaceStyle();
  if (S.sub.open) {
    fetchSubsurfaceOrebody({ preserveCutoff: false });
  } else {
    clearSubsurfaceMeshes();
  }
}

function layoutStructuralKey(layout, bpStat) {
  const q = (v, step) => Math.round((Number(v) || 0) / step);
  return JSON.stringify({
    bpStat,
    roads: layout.roads || null,
    pits: (layout.pits || []).map((p) => [
      p.id, p.rect, p.depth, p.bench_height, p.batter_angle_deg, p.berm_width_m,
      p.current_bench, p.ramp, p.topsoil_stripped, p.overburden_free_dig_done,
      p.pushback_count, p.loading_point, q(p.topsoil_stripped_m3, 200),
      q(p.wall_ramp?.drop_m, 0.5),
    ]),
    dumps: (layout.dumps || []).map((d) => [
      d.id, d.kind, d.waste_class, d.rect, d.lift_height, d.max_lifts,
      d.current_lift, q(d.max_built_height_m, 0.5),
      d.capacity_state, d.extension_count, d.tip_point,
      (d.tonnes || 0) > 0, q(d.loose_m3, 2500), q(d.rehab_frac, 0.05),
    ]),
    plants: (layout.plants || []).map((pl) => [
      pl.id, pl.rect, pl.route, pl.state, pl.throughput_tpd,
    ]),
    tsfs: (layout.tsfs || []).map((t) => [
      t.id, t.rect, t.dam_height_m, t.min_freeboard_m, t.raises_count, t.active_spigot_index,
      q(t.beach_height_m, 0.25), q(t.pond_depth_m, 0.20), q(t.freeboard_m, 0.25),
    ]),
    water_ponds: (layout.water_ponds || []).map((w) => [
      w.id, w.rect, w.kind, w.depth_m, w.capacity_m3,
      q(w.capacity_m3 > 0 ? w.volume_m3 / w.capacity_m3 : 0, 0.04),
    ]),
    conveyors: (layout.conveyors || []).map((c) => [
      c.id, c.stockpile_id, c.plant_id, c.points, c.state,
    ]),
    pipelines: layout.pipelines || null,
    channels: layout.channels || null,
    water_pipes: layout.water_pipes || null,
    pumps: layout.pumps || null,
  });
}

function updateLayoutLabelTexts(layout) {
  const lbls = S.layoutLabels;
  if (!lbls) return;
  for (const dump of layout.dumps || []) {
    const el = lbls.dumps?.get(dump.id);
    if (!el) continue;
    if (dump.kind === 'ore') {
      const baseName = `Ore stockpile ${dump.id}`;
      if (dump.tonnes > 0) {
        const gTxt = S.deposit === 'copper'
          ? `${Number(dump.cu_pct || 0).toFixed(2)}% Cu`
          : (S.deposit === 'iron'
            ? `${Number(dump.fe_pct || 0).toFixed(1)}% Fe`
            : `${Number(dump.grade_gt || 0).toFixed(2)} g/t`);
        el.textContent = `${baseName} (${fmt(dump.tonnes)} t @ ${gTxt})`;
      } else {
        el.textContent = baseName;
      }
    } else if (dump.waste_class === 'paf') {
      const baseName = `PAF dump ${dump.id}`;
      el.textContent = dump.tonnes > 0 ? `${baseName} (${fmt(dump.tonnes)} t PAF)` : baseName;
    } else if (dump.kind === 'topsoil') {
      const baseName = `Topsoil pile ${dump.id}`;
      el.textContent = dump.tonnes > 0 ? `${baseName} (${fmt(dump.tonnes)} t saved)` : baseName;
    }
  }
  for (const pl of layout.plants || []) {
    const el = lbls.plants?.get(pl.id);
    if (!el) continue;
    const prodTxt = pl.fe_recovered_t > 0
      ? `${fmt(pl.fe_recovered_t)} t Fe`
      : (pl.cu_recovered_t > 0 && pl.gold_recovered_oz > 0
        ? `${fmt(pl.gold_recovered_oz, 1)} oz Au · ${fmt(pl.cu_recovered_t, 1)} t Cu`
        : (pl.cu_recovered_t > 0 ? `${fmt(pl.cu_recovered_t, 1)} t Cu` : `${fmt(pl.gold_recovered_oz, 1)} oz Au`));
    el.textContent = `${pl.route_label || 'Plant'} ${pl.id} (${fmt(pl.throughput_tpd)} t/d · ${pl.state} · ${prodTxt})`;
  }
  for (const tsf of layout.tsfs || []) {
    const el = lbls.tsfs?.get(tsf.id);
    if (!el) continue;
    el.textContent = `TSF ${tsf.id} (${fmt(tsf.solids_t)} t · pond ${fmt(tsf.pond_volume_m3)} m³ · FB ${Number(tsf.freeboard_m).toFixed(1)} m)`;
  }
  for (const cv of layout.conveyors || []) {
    const el = lbls.conveyors?.get(cv.id);
    if (el) {
      const rateTxt = Number(cv.rate_tph ?? 0) > 0
        ? `${fmt(cv.rate_tph, 1)} t/h · ${fmt(cv.utilization_pct ?? 0, 0)}%`
        : String(cv.state || 'standby').replace(/_/g, ' ');
      el.textContent = `Conveyor ${cv.id} (${Math.round(cv.length_m || 0)} m · ${rateTxt})`;
    }
  }
  for (const wp of layout.water_ponds || []) {
    const el = lbls.ponds?.get(wp.id);
    if (!el) continue;
    const fillFrac = wp.capacity_m3 > 0 ? Math.max(0, Math.min(1, wp.volume_m3 / wp.capacity_m3)) : 0;
    el.textContent = `${wp.label} ${wp.id} (${Math.round(fillFrac * 100)}% · ${fmt(wp.volume_m3)} / ${fmt(wp.capacity_m3)} m³)`;
  }
}

function updateLayout(layout) {
  if (!layout) return;
  S.lastLayout = layout;
  updateDrillholes(layout.drillholes);
  renderCoreLog();
  const bpStat = S.lastBlueprint?.facility_status || {};
  const key = layoutStructuralKey(layout, bpStat);
  if (key === S.layoutKey) {
    updateLayoutLabelTexts(layout);
    return;
  }
  S.layoutKey = key;
  buildLayout(layout);
  refreshAssignOptions();
}

// ------------------------------------------------ Phase 14: 2D Blueprint & 3D Staged Construction
let _bpVisualKey = '';
let _bpPrevMode = false;
let _camGlide = null;

controls.addEventListener('start', () => { _camGlide = null; });

function glideCameraTo(targetVec, posVec, durationSec = 0.72) {
  _camGlide = {
    t0: performance.now(),
    durMs: Math.max(120, durationSec * 1000),
    tStart: controls.target.clone(),
    tEnd: targetVec.clone(),
    pStart: camera.position.clone(),
    pEnd: posVec.clone(),
  };
}

function computeMineFocusCenter(bp) {
  const cx = (S.nx * S.cell) / 2;
  const cy = (S.ny * S.cell) / 2;
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  const addRect = (r) => {
    if (!Array.isArray(r) || r.length < 4) return;
    minX = Math.min(minX, r[0]); maxX = Math.max(maxX, r[0] + r[2]);
    minY = Math.min(minY, r[1]); maxY = Math.max(maxY, r[1] + r[3]);
  };
  for (const t of (bp?.tasks || [])) addRect(t.geometry?.rect);
  const lay = S.lastLayout || {};
  for (const k of ['pits', 'dumps', 'plants', 'tsfs', 'water_ponds']) {
    for (const o of (lay[k] || [])) addRect(o.rect);
  }
  if (!Number.isFinite(minX)) return { fx: cx, fy: cy, span: 220 };
  return {
    fx: (minX + maxX) / 2,
    fy: (minY + maxY) / 2,
    span: Math.max(140, Math.min(340, Math.hypot(maxX - minX, maxY - minY))),
  };
}

function updateBlueprintVisuals(bp) {
  S.lastBlueprint = bp || null;
  const modeOn = Boolean(bp?.mode);
  const btn = $('btn-blueprint-mode');
  if (btn) btn.classList.toggle('active', modeOn);

  // Smoothly glide between 2D Top-Down Blueprint view and auto-framed 3D Operations view on mode transitions
  if (modeOn !== _bpPrevMode && S.heights) {
    _bpPrevMode = modeOn;
    const cx = (S.nx * S.cell) / 2;
    const cy = (S.ny * S.cell) / 2;
    if (modeOn) {
      glideCameraTo(new THREE.Vector3(cx, 0, -cy), new THREE.Vector3(cx, 480, -cy + 4), 0.65);
    } else {
      const { fx, fy, span } = computeMineFocusCenter(bp);
      const dist = span * 1.05;
      glideCameraTo(
        new THREE.Vector3(fx, 0, -(fy - 14)),
        new THREE.Vector3(fx - dist * 0.36, Math.max(155, span * 0.78), -(fy - 14) + dist * 0.92),
        0.78,
      );
    }
  }

  // Update Blueprint Schedule & Approval HUD Bar
  const bar = $('blueprint-bar');
  const badge = $('bp-stage-badge');
  const txt = $('bp-summary-text');
  const progWrap = $('bp-prog-wrap');
  const progFill = $('bp-prog-fill');
  const btnApp = $('btn-bp-approve');
  const btnUndo = $('btn-bp-undo');
  const btnExit = $('btn-bp-exit');
  const tasks = Array.isArray(bp?.tasks) ? bp.tasks : [];
  const unapproved = Number(bp?.unapproved_tasks || 0);
  const active = bp?.active_task || null;
  const hasPending = tasks.some((t) => t.status !== 'built');
  if (bar) {
    const showBar = modeOn || unapproved > 0 || Boolean(active);
    bar.hidden = !showBar;
    if (showBar) {
      bar.style.top = '';
      const conEl = $('console');
      const conRect = conEl && !conEl.hidden ? conEl.getBoundingClientRect() : null;
      const bottomPx = conRect && conRect.height > 0
        ? Math.max(16, Math.round(window.innerHeight - conRect.top + 8))
        : 16;
      bar.style.bottom = `${bottomPx}px`;
      if (active) {
        if (badge) { badge.textContent = `STAGE ${active.stage}`; badge.classList.add('building'); }
        if (txt) {
          txt.textContent = `${active.label} (${Math.round(active.progress * 100)}% · ${active.equipment_label}) — ${bp.built_tasks}/${bp.total_tasks} built · ${Number(bp.remaining_hours || 0).toFixed(1)} h left`;
        }
        if (progWrap) progWrap.hidden = false;
        if (progFill) progFill.style.width = `${Math.round(Number(bp.overall_progress || 0) * 100)}%`;
      } else {
        if (badge) { badge.textContent = '2D BLUEPRINT'; badge.classList.remove('building'); }
        if (txt) {
          txt.textContent = unapproved > 0
            ? `${unapproved} planned item(s) · Est. CAPEX $${fmt(bp.total_capex_usd || 0)} · ${Number(bp.remaining_hours || 0).toFixed(0)} h build — nothing exists until approved`
            : '2D Blueprint Mode: pick Draw tools on the left to lay out planned footprints ($0 upfront CAPEX).';
        }
        if (progWrap) progWrap.hidden = true;
      }
      if (btnApp) btnApp.hidden = !(unapproved > 0);
      if (btnUndo) btnUndo.hidden = !(unapproved > 0);
      if (btnExit) btnExit.hidden = !modeOn;
    }
  }
  const schedPanel = $('bp-schedule-panel');
  if (schedPanel && !schedPanel.hidden) {
    renderBlueprintSchedule(bp);
  }

  // Build 3D/2D architectural overlays (grid, dashed cyan planned footprints, amber building scaffolding, early works)
  const key = JSON.stringify({
    mode: modeOn,
    ew: bp?.early_works || null,
    tasks: tasks.filter((t) => t.status !== 'built').map((t) => [t.id, t.status, Math.round(t.progress * 20), t.geometry]),
    ewBuilt: tasks.filter((t) => t.stage === 1).map((t) => [t.kind, t.status, Math.round(t.progress * 10)]),
  });
  if (key === _bpVisualKey) return;
  _bpVisualKey = key;

  if (S.blueprintGroup) {
    removeGroup(S.blueprintGroup);
    S.blueprintGroup = null;
  }
  S.constructionRigs = [];
  if (!S.heights || (!modeOn && !hasPending && !bp?.early_works)) return;

  const g = new THREE.Group();
  const mapW = S.nx * S.cell;
  const mapH = S.ny * S.cell;

  // 1. Crisp architectural cyan blueprint grid in 2D Blueprint Mode
  if (modeOn) {
    const grid = new THREE.GridHelper(Math.max(mapW, mapH), 20, 0x38bdf8, 0x0c4a6e);
    grid.position.set(mapW / 2, 0.35, -mapH / 2);
    grid.material.transparent = true;
    grid.material.opacity = 0.45;
    g.add(grid);
  }

  // 2. Stage 1 Early Works 3D assets (Laydown Stockyard, Site Office Trailer, Initial Access Road)
  const ew = bp?.early_works;
  if (ew && ew.status !== 'planned') {
    const lay = ew.laydown_rect;
    if (Array.isArray(lay) && lay.length === 4) {
      const [lx, ly, lw, ll] = lay;
      const lz = heightAt(lx + lw / 2, ly + ll / 2);
      const padMat = new THREE.MeshStandardMaterial({ color: 0x64748b, roughness: 0.92 });
      const pad = new THREE.Mesh(new THREE.BoxGeometry(lw, 0.35, ll), padMat);
      pad.position.copy(toV(lx + lw / 2, ly + ll / 2, lz + 0.18));
      g.add(pad);
      // Support shipping containers / laydown stock
      const cMat1 = new THREE.MeshStandardMaterial({ color: 0x0284c7, roughness: 0.6 });
      const cMat2 = new THREE.MeshStandardMaterial({ color: 0xd97706, roughness: 0.6 });
      const c1 = new THREE.Mesh(new THREE.BoxGeometry(10, 2.8, 3.2), cMat1);
      c1.position.copy(toV(lx + 10, ly + 8, lz + 1.6)); g.add(c1);
      const c2 = new THREE.Mesh(new THREE.BoxGeometry(10, 2.8, 3.2), cMat2);
      c2.position.copy(toV(lx + 24, ly + 8, lz + 1.6)); g.add(c2);
      const ewTag = label('Early Works: Laydown Yard', 'label label-facility');
      ewTag.position.copy(toV(lx + lw / 2, ly - 3, lz + 4.2));
      g.add(ewTag);
    }
    const off = ew.office_rect;
    if (Array.isArray(off) && off.length === 4) {
      const [ox, oy, ow, ol] = off;
      const oz = heightAt(ox + ow / 2, oy + ol / 2);
      const trMat = new THREE.MeshStandardMaterial({ color: 0xf1f5f9, roughness: 0.55 });
      const roofMat = new THREE.MeshStandardMaterial({ color: 0x0369a1, roughness: 0.5 });
      const body = new THREE.Mesh(new THREE.BoxGeometry(ow * 0.85, 3.4, ol * 0.72), trMat);
      body.position.copy(toV(ox + ow / 2, oy + ol / 2, oz + 1.9)); g.add(body);
      const roof = new THREE.Mesh(new THREE.BoxGeometry(ow * 0.88, 0.45, ol * 0.76), roofMat);
      roof.position.copy(toV(ox + ow / 2, oy + ol / 2, oz + 3.8)); g.add(roof);
      const oTag = label('Site Office Trailer', 'label label-facility');
      oTag.position.copy(toV(ox + ow / 2, oy - 2, oz + 5.2));
      g.add(oTag);
    }
    const acc = ew.access_points;
    if (Array.isArray(acc) && acc.length >= 2) {
      const rMat = new THREE.MeshStandardMaterial({ color: 0x78716c, roughness: 0.95 });
      for (let i = 0; i < acc.length - 1; i++) {
        const [x1, y1] = acc[i], [x2, y2] = acc[i + 1];
        const segLen = Math.hypot(x2 - x1, y2 - y1);
        if (segLen < 0.5) continue;
        const mx = (x1 + x2) / 2, my = (y1 + y2) / 2;
        const mz = heightAt(mx, my);
        const strip = new THREE.Mesh(new THREE.BoxGeometry(segLen, 0.28, 7.5), rMat);
        strip.position.copy(toV(mx, my, mz + 0.16));
        strip.rotation.y = Math.atan2(y2 - y1, x2 - x1);
        g.add(strip);
      }
    }
  }

  // 3. Planned (dashed cyan) & Building (amber scaffolding + progress) overlays
  for (const t of tasks) {
    if (t.status === 'built') continue;
    const isBld = t.status === 'building';
    const col = isBld ? 0xf59e0b : 0x38bdf8;
    const geom = t.geometry || {};
    const statusTag = isBld ? `BUILDING ${Math.round(t.progress * 100)}%` : 'PLANNED';

    if (Array.isArray(geom.rect) && geom.rect.length === 4) {
      const [rx, ry, rw, rl] = geom.rect;
      const rz = heightAt(rx + rw / 2, ry + rl / 2);
      // Translucent architectural footprint fill
      const fill = new THREE.Mesh(
        new THREE.PlaneGeometry(rw, rl),
        new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: isBld ? 0.24 : 0.16, side: THREE.DoubleSide, depthWrite: false }),
      );
      fill.rotation.x = -Math.PI / 2;
      fill.position.copy(toV(rx + rw / 2, ry + rl / 2, rz + 0.55));
      g.add(fill);
      g.add(outline(geom.rect, col));
      if (isBld) {
        // Rising amber construction wireframe scaled by build progress (dispose temp BoxGeometry immediately!)
        const scH = Math.max(2.0, (2.0 + 10.0 * t.progress));
        const scBoxGeo = new THREE.BoxGeometry(rw * 0.92, scH, rl * 0.92);
        const scEdgesGeo = new THREE.EdgesGeometry(scBoxGeo);
        scBoxGeo.dispose();
        const wire = new THREE.LineSegments(
          scEdgesGeo,
          new THREE.LineBasicMaterial({ color: 0xfbbf24 }),
        );
        wire.position.copy(toV(rx + rw / 2, ry + rl / 2, rz + scH / 2 + 0.3));
        g.add(wire);
        // Animated construction tower crane (slews smoothly in animate() with zero allocations)
        const craneMat = new THREE.MeshStandardMaterial({ color: 0xf59e0b, roughness: 0.45, metalness: 0.35 });
        const mastH = Math.max(14, scH + 6);
        const mast = new THREE.Mesh(new THREE.BoxGeometry(1.6, mastH, 1.6), craneMat);
        const cxCrane = rx + Math.min(rw * 0.2, 8), cyCrane = ry + Math.min(rl * 0.2, 8);
        mast.position.copy(toV(cxCrane, cyCrane, rz + mastH / 2));
        g.add(mast);
        const jibPivot = new THREE.Group();
        jibPivot.position.copy(toV(cxCrane, cyCrane, rz + mastH));
        const jibLen = Math.max(16, Math.min(rw, rl) * 0.55);
        const jib = new THREE.Mesh(new THREE.BoxGeometry(jibLen, 1.1, 1.1), craneMat);
        jib.position.set(jibLen * 0.35, 0, 0);
        jibPivot.add(jib);
        const beacon = new THREE.Mesh(new THREE.SphereGeometry(0.95, 8, 8), BEACON_MAT);
        beacon.position.set(0, 1.4, 0);
        jibPivot.add(beacon);
        g.add(jibPivot);
        S.constructionRigs.push({ pivot: jibPivot, phase: (t.id || 1) * 1.1 });
      }
      const tag = label(`[${statusTag}] ${t.label}`, 'label label-facility');
      tag.position.copy(toV(rx + rw / 2, ry + rl / 2, rz + (isBld ? 11.0 : 5.5)));
      g.add(tag);
    } else if (Array.isArray(geom.points) && geom.points.length >= 2) {
      const pts3 = geom.points.map(([px, py]) => toV(px, py, heightAt(px, py) + 1.1));
      const lineGeo = new THREE.BufferGeometry().setFromPoints(pts3);
      const lineMat = new THREE.LineDashedMaterial({ color: col, dashSize: 4, gapSize: 2.5 });
      const line = new THREE.Line(lineGeo, lineMat);
      line.computeLineDistances();
      g.add(line);
      // Stage V57: Progressive solid amber built segment + moving grader/pipelayer rig along linear builds
      if (isBld) {
        const cum = [0];
        let totalLen = 0;
        for (let i = 1; i < geom.points.length; i++) {
          totalLen += Math.hypot(geom.points[i][0] - geom.points[i - 1][0], geom.points[i][1] - geom.points[i - 1][1]);
          cum.push(totalLen);
        }
        const prog = Math.max(0.02, Math.min(1.0, Number(t.progress || 0)));
        const targetDist = totalLen * prog;
        const builtPts = [];
        let headX = geom.points[0][0], headY = geom.points[0][1], headAng = 0;
        if (totalLen > 1e-3) {
          builtPts.push(toV(geom.points[0][0], geom.points[0][1], heightAt(geom.points[0][0], geom.points[0][1]) + 1.35));
          for (let i = 1; i < geom.points.length; i++) {
            const [ax, ay] = geom.points[i - 1];
            const [bx, by] = geom.points[i];
            if (cum[i] <= targetDist) {
              builtPts.push(toV(bx, by, heightAt(bx, by) + 1.35));
              headX = bx; headY = by; headAng = Math.atan2(by - ay, bx - ax);
            } else {
              const segL = Math.max(1e-6, cum[i] - cum[i - 1]);
              const u = Math.max(0, Math.min(1, (targetDist - cum[i - 1]) / segL));
              headX = ax + (bx - ax) * u;
              headY = ay + (by - ay) * u;
              headAng = Math.atan2(by - ay, bx - ax);
              builtPts.push(toV(headX, headY, heightAt(headX, headY) + 1.35));
              break;
            }
          }
        }
        if (builtPts.length >= 2) {
          const solidGeo = new THREE.BufferGeometry().setFromPoints(builtPts);
          const solidMat = new THREE.LineBasicMaterial({ color: 0xfbbf24 });
          g.add(new THREE.Line(solidGeo, solidMat));
        }
        const hz = heightAt(headX, headY);
        const rigMat = new THREE.MeshStandardMaterial({ color: 0xf59e0b, roughness: 0.45, metalness: 0.35 });
        const rigBody = new THREE.Mesh(new THREE.BoxGeometry(6.5, 2.4, 3.2), rigMat);
        rigBody.position.copy(toV(headX, headY, hz + 1.4));
        rigBody.rotation.y = headAng;
        g.add(rigBody);
        const rigBeacon = new THREE.Mesh(new THREE.SphereGeometry(0.85, 8, 8), BEACON_MAT);
        rigBeacon.position.copy(toV(headX, headY, hz + 3.2));
        g.add(rigBeacon);
      }
      const mid = geom.points[Math.floor(geom.points.length / 2)];
      const tag = label(`[${statusTag}] ${t.label}`, 'label label-facility');
      tag.position.copy(toV(mid[0], mid[1], heightAt(mid[0], mid[1]) + 4.5));
      g.add(tag);
    } else if (Array.isArray(geom.point) && geom.point.length === 2) {
      const [px, py] = geom.point;
      const pz = heightAt(px, py);
      const ring = new THREE.Mesh(
        new THREE.RingGeometry(3.5, 5.0, 20),
        new THREE.MeshBasicMaterial({ color: col, side: THREE.DoubleSide }),
      );
      ring.rotation.x = -Math.PI / 2;
      ring.position.copy(toV(px, py, pz + 0.7));
      g.add(ring);
    }
  }

  scene.add(g);
  S.blueprintGroup = g;
}

// ---------------------------------------------------------------- clicks & proposals
const CLICK_POLE_MAT = new THREE.MeshLambertMaterial({ color: 0x4fc3f7 });
const CLICK_HEAD_MAT = new THREE.MeshLambertMaterial({ color: 0xff7043 });

function updateClicks(clicks) {
  const list = Array.isArray(clicks) ? clicks : [];
  const btn = $('btn-clear-clicks');
  if (btn) btn.textContent = list.length ? `Clear points (${list.length})` : 'Clear points';
  const key = JSON.stringify(list);
  if (key === S.clicksKey) return;
  S.clicksKey = key;
  removeGroup(S.clicksGroup, false);
  S.clicksGroup = null;
  if (!list.length || !S.heights) return;
  const g = new THREE.Group();
  const poleH = 8;
  for (let i = 0; i < list.length; i++) {
    const [x, y] = list[i];
    const z = heightAt(x, y);
    const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.45, 0.45, poleH, 8), CLICK_POLE_MAT);
    pole.position.copy(toV(x, y, z + poleH / 2));
    g.add(pole);
    const head = new THREE.Mesh(new THREE.SphereGeometry(1.1, 10, 10), CLICK_HEAD_MAT);
    head.position.copy(toV(x, y, z + poleH));
    g.add(head);
    const tag = label(`P${i + 1}`, 'label label-click');
    tag.position.copy(toV(x, y, z + poleH + 2.5));
    g.add(tag);
  }
  scene.add(g);
  S.clicksGroup = g;
}

function pendingSummary(pending) {
  if (!pending) return '';
  if (pending.type === 'pit') {
    const [, , w, l] = pending.rect;
    const batter = pending.batter_angle_deg != null ? `, ${Number(pending.batter_angle_deg)}° batter` : '';
    const berm = pending.berm_width_m != null ? `, ${Number(pending.berm_width_m)} m berm` : '';
    const gt = pending.geotech
      ? `, FoS ${Number(pending.geotech.wall_fos).toFixed(2)} ${String(pending.geotech.stability_status || '').toUpperCase()}`
      : '';
    return `Pending pit (${w}×${l} m, ${pending.depth} m deep${batter}${berm}${gt})`;
  }
  if (pending.type === 'dump') {
    const [, , w, l] = pending.rect;
    return `Pending dump (${w}×${l} m, ${pending.lift_height} m lifts)`;
  }
  if (pending.type === 'stockpile') {
    const [, , w, l] = pending.rect;
    return `Pending ore stockpile (${w}×${l} m, ${pending.lift_height} m lifts)`;
  }
  if (pending.type === 'paf_dump') {
    const [, , w, l] = pending.rect;
    return `Pending PAF waste dump (${w}×${l} m, ${pending.lift_height} m lifts)`;
  }
  if (pending.type === 'topsoil') {
    const [, , w, l] = pending.rect;
    return `Pending topsoil stockpile (${w}×${l} m, ${pending.lift_height} m lifts)`;
  }
  if (pending.type === 'plant') {
    const [, , w, l] = pending.rect;
    return `Pending plant (${w}×${l} m, ${fmt(pending.throughput_tpd)} t/day)`;
  }
  if (pending.type === 'tsf') {
    const [, , w, l] = pending.rect;
    return `Pending TSF (${w}×${l} m, ${pending.dam_height_m} m dam)`;
  }
  if (pending.type === 'road') {
    return `Pending haul road (${pending.points.length} points)`;
  }
  if (pending.type === 'auto_roads') {
    const n = Number(pending.count || (pending.roads || []).length);
    return `Pending auto-routed haul network (${n} road${n === 1 ? '' : 's'}, ${Math.round(pending.total_length_m || 0)} m, max ${Number(pending.max_grade_pct || 0).toFixed(1)}% grade, CAPEX $${fmt(pending.capex_usd || 0)})`;
  }
  if (pending.type === 'conveyor') {
    return `Pending Ore Conveyor (${Math.round(pending.length_m || 0)} m, CAPEX $${fmt(pending.capex_usd || 0)})`;
  }
  if (pending.type === 'pipeline') {
    return `Pending Slurry & Reclaim Pipe (${Math.round(pending.length_m || 0)} m, CAPEX $${fmt(pending.capex_usd || 0)})`;
  }
  if (pending.type === 'water_pond') {
    const [, , w, l] = pending.rect;
    return `Pending ${pending.label || 'Water Pond'} (${w}×${l} m, ${fmt(pending.capacity_m3 || 0)} m³)`;
  }
  if (pending.type === 'channel') {
    return `Pending ${pending.label || 'Channel'} (${Math.round(pending.length_m || 0)} m, CAPEX $${fmt(pending.capex_usd || 0)})`;
  }
  if (pending.type === 'water_pipe') {
    return `Pending Water Pipe (${pending.source} → ${pending.dest}, ${Math.round(pending.length_m || 0)} m)`;
  }
  if (pending.type === 'pump') {
    return `Pending Pump Station (${fmt(pending.capacity_m3_day || 3000)} m³/d, CAPEX $${fmt(pending.capex_usd || 0)})`;
  }
  return `Pending ${pending.type || 'proposal'}`;
}

function updatePending(pending) {
  const bar = $('pending-bar');
  if (bar) {
    bar.hidden = !pending;
    if (pending) $('pending-text').textContent = pendingSummary(pending);
  }
  const key = JSON.stringify(pending || null);
  if (key === S.pendingKey) return;
  S.pendingKey = key;
  removeGroup(S.pendingGroup);
  S.pendingGroup = null;
  if (!pending || !S.heights) return;

  const g = new THREE.Group();
  const lift = 0.8;
  if ((pending.type === 'pit' || pending.type === 'dump' || pending.type === 'stockpile' || pending.type === 'paf_dump' || pending.type === 'topsoil' || pending.type === 'plant' || pending.type === 'tsf' || pending.type === 'water_pond') && Array.isArray(pending.rect)) {
    const [x, y, w, l] = pending.rect;
    const colour = pending.type === 'pit'
      ? 0xf2b632
      : (pending.type === 'stockpile' ? 0xffd54f
        : (pending.type === 'paf_dump' ? 0xc084fc
          : (pending.type === 'topsoil' ? 0x4ade80
            : (pending.type === 'plant' ? 0x26c6da : (pending.type === 'tsf' || pending.type === 'water_pond' ? 0x38bdf8 : 0xffffff)))));
    const pts = [[x, y], [x + w, y], [x + w, y + l], [x, y + l], [x, y]]
      .map(([px, py]) => toV(px, py, heightAt(px, py) + lift));
    g.add(dashedLine(pts, colour));
    const tag = label(pendingSummary(pending));
    tag.position.copy(toV(x + w / 2, y + l + 6, heightAt(x + w / 2, y + l) + 2.5));
    g.add(tag);
  } else if ((pending.type === 'road' || pending.type === 'conveyor' || pending.type === 'pipeline' || pending.type === 'channel' || pending.type === 'water_pipe') && Array.isArray(pending.points) && pending.points.length >= 2) {
    const pts = pending.points.map(([px, py]) => toV(px, py, heightAt(px, py) + lift));
    const col = pending.type === 'conveyor'
      ? 0xf59e0b
      : (pending.type === 'pipeline' || pending.type === 'water_pipe' ? 0x38bdf8
        : (pending.type === 'channel' ? 0x2dd4bf : 0xffe082));
    g.add(dashedLine(pts, col));
    const mid = pending.points[Math.floor(pending.points.length / 2)];
    const tag = label(pendingSummary(pending));
    tag.position.copy(toV(mid[0], mid[1], heightAt(mid[0], mid[1]) + 2.5));
    g.add(tag);
  } else if (pending.type === 'auto_roads' && Array.isArray(pending.roads)) {
    for (const r of pending.roads) {
      if (!Array.isArray(r.points) || r.points.length < 2) continue;
      const pts = r.points.map(([px, py]) => toV(px, py, heightAt(px, py) + lift));
      g.add(dashedLine(pts, 0xffe082));
      const mid = r.points[Math.floor(r.points.length / 2)];
      const tag = label(`${r.label} (${Math.round(r.length_m || 0)} m · max ${Number(r.max_grade_pct || 0).toFixed(1)}%)`);
      tag.position.copy(toV(mid[0], mid[1], heightAt(mid[0], mid[1]) + 2.5));
      g.add(tag);
    }
  } else if (pending.type === 'pump' && pending.x != null && pending.y != null) {
    const pz = heightAt(pending.x, pending.y);
    const marker = new THREE.Mesh(
      new THREE.CylinderGeometry(2.5, 2.5, 3.0, 14),
      new THREE.MeshBasicMaterial({ color: 0x38bdf8, wireframe: true }),
    );
    marker.position.copy(toV(pending.x, pending.y, pz + 1.5));
    g.add(marker);
    const tag = label(pendingSummary(pending));
    tag.position.copy(toV(pending.x, pending.y, pz + 5.0));
    g.add(tag);
  }
  scene.add(g);
  S.pendingGroup = g;
}

// ---------------------------------------------------------------- equipment
const mat = (c, roughness = 0.52, metalness = 0.18) => new THREE.MeshStandardMaterial({ color: c, roughness, metalness });
const YELLOW = mat(0xf2b632, 0.36, 0.24), DARK = mat(0x282c32, 0.86, 0.12), GREY = mat(0x8894a0, 0.42, 0.35);
const WASTE_LOAD = mat(0x8a6a4a, 0.95, 0.02), ORE_LOAD = mat(0xe8bd42, 0.78, 0.15), PAF_LOAD = mat(0x8b3fd9, 0.85, 0.08), TOPSOIL_LOAD = mat(0x4b3621, 0.96, 0.02);
const BEACON_MAT = new THREE.MeshStandardMaterial({ color: 0xffb300, emissive: 0xff8f00, emissiveIntensity: 1.4, roughness: 0.2, metalness: 0.1 });
const HEADLIGHT_MAT = new THREE.MeshStandardMaterial({ color: 0xfffde7, emissive: 0xfff5c0, emissiveIntensity: 1.2, roughness: 0.15, metalness: 0.1 });
const DUST_PUFF_MAT = new THREE.MeshBasicMaterial({ color: 0xc2b29a, transparent: true, opacity: 0.34, depthWrite: false });
BEACON_MAT.userData.shared = true;
HEADLIGHT_MAT.userData.shared = true;
DUST_PUFF_MAT.userData.shared = true;

function addSafetyBeacon(parent, x, y, z) {
  const b = new THREE.Mesh(new THREE.CylinderGeometry(0.24, 0.28, 0.42, 8), BEACON_MAT);
  b.position.set(x, y, z);
  parent.add(b);
  return b;
}

const UNIT_BOX_GEO = new THREE.BoxGeometry(1, 1, 1);
UNIT_BOX_GEO.userData.shared = true;

function box(w, h, d, m, x, y, z) {
  const b = new THREE.Mesh(UNIT_BOX_GEO, m);
  b.scale.set(w, h, d);
  b.position.set(x, y, z);
  b.castShadow = true;
  b.receiveShadow = true;
  return b;
}

function makeTruck(id, labelPrefix = 'T') {
  // Built facing +X (the sim's heading 0 = east). About a 90 t rigid hauler with hydraulic tipping bed.
  const g = new THREE.Group();
  g.add(box(9.5, 1.0, 4.6, DARK, 0, 1.6, 0));
  for (const [x, z] of [[3.2, 2.4], [3.2, -2.4], [-2.8, 2.4], [-2.8, -2.4]]) {
    const w = new THREE.Mesh(new THREE.CylinderGeometry(1.4, 1.4, 1.0, 16), DARK);
    w.rotation.x = Math.PI / 2;
    w.position.set(x, 1.4, z);
    w.castShadow = true;
    g.add(w);
  }
  // Cab & hood (fixed on chassis) + headlights + amber roof safety beacon
  g.add(box(2.4, 2.2, 5.2, YELLOW, 3.4, 3.0, 0));
  g.add(box(1.6, 1.4, 1.8, GREY, 3.6, 4.6, 1.5));
  g.add(box(0.22, 0.42, 0.65, HEADLIGHT_MAT, 4.65, 2.45, -1.65));
  g.add(box(0.22, 0.42, 0.65, HEADLIGHT_MAT, 4.65, 2.45, 1.65));
  addSafetyBeacon(g, 3.6, 5.52, 1.5);

  // Subtle trailing haul-road dust puffs (pre-allocated, zero GC churn)
  const dustPuffs = [];
  for (let di = 0; di < 3; di++) {
    const p = new THREE.Mesh(new THREE.SphereGeometry(0.95, 7, 6), DUST_PUFF_MAT.clone());
    p.visible = false;
    g.add(p);
    dustPuffs.push({ mesh: p, offset: di / 3 });
  }

  // Hinged dump bed pivoted at rear tailgate hinge (-4.2, 2.1, 0)
  const bedPivot = new THREE.Group();
  bedPivot.position.set(-4.2, 2.1, 0);
  bedPivot.add(box(6.6, 2.4, 5.4, YELLOW, 2.9, 1.2, 0));
  // Canopy visor over cab
  bedPivot.add(box(1.8, 0.3, 5.2, YELLOW, 6.2, 2.45, 0));
  const load = new THREE.Mesh(new THREE.BoxGeometry(6.0, 1.6, 4.8), WASTE_LOAD);
  load.position.set(2.9, 2.5, 0);
  load.castShadow = true;
  load.receiveShadow = true;
  load.visible = false;
  bedPivot.add(load);
  g.add(bedPivot);

  // Twin hydraulic lift cylinders beneath the dump bed
  const cylMat = mat(0xd1d5db);
  const cyls = [];
  for (const cz of [-1.4, 1.4]) {
    const c = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.28, 1.0, 8), cylMat);
    c.position.set(0.2, 2.1, cz);
    c.visible = false;
    g.add(c);
    cyls.push(c);
  }

  // Falling rock stream pouring off rear tailgate while dumping
  const dumpStream = new THREE.Group();
  dumpStream.position.set(-4.6, 2.2, 0);
  dumpStream.visible = false;
  const streamChunks = [];
  for (let i = 0; i < 6; i++) {
    const ch = new THREE.Mesh(new THREE.BoxGeometry(0.75, 0.65, 0.75), WASTE_LOAD);
    ch.position.set(-0.3 - (i % 3) * 0.45, -i * 0.35, ((i % 2) - 0.5) * 2.2);
    dumpStream.add(ch);
    streamChunks.push(ch);
  }
  g.add(dumpStream);

  g.userData.load = load;
  g.userData.bedPivot = bedPivot;
  g.userData.cyls = cyls;
  g.userData.dumpStream = dumpStream;
  g.userData.streamChunks = streamChunks;
  g.userData.dustPuffs = dustPuffs;
  g.userData.bedAngle = 0;
  g.userData.dumpPhase = 0;

  const tag = label(`${labelPrefix}${id}`);
  tag.position.set(0, 8, 0);
  g.add(tag);
  scene.add(g);
  return { obj: g, target: null };
}

function buildSiteSupportProps(g, layout, roads) {
  if (!S.heights) return;
  const maxX = S.nx * S.cell, maxY = S.ny * S.cell;
  const rects = [
    ...(layout.pits || []).map((o) => o.rect),
    ...(layout.dumps || []).map((o) => o.rect),
    ...(layout.plants || []).map((o) => o.rect),
    ...(layout.tsfs || []).map((o) => o.rect),
    ...(layout.water_ponds || []).map((o) => o.rect),
  ].filter(Array.isArray);

  function distToSegment(px, py, x1, y1, x2, y2) {
    const dx = x2 - x1, dy = y2 - y1;
    const l2 = dx * dx + dy * dy;
    if (l2 < 1e-6) return Math.hypot(px - x1, py - y1);
    const t = Math.max(0, Math.min(1, ((px - x1) * dx + (py - y1) * dy) / l2));
    return Math.hypot(px - (x1 + t * dx), py - (y1 + t * dy));
  }

  const placed = [];
  function isClear(x, y, pad = 10, roadClear = 11.5) {
    if (x < 18 || x > maxX - 18 || y < 18 || y > maxY - 18) return false;
    for (const [rx, ry, rw, rl] of rects) {
      if (x >= rx - pad && x <= rx + rw + pad && y >= ry - pad && y <= ry + rl + pad) return false;
    }
    for (const pts of roads) {
      if (!pts || pts.length < 2) continue;
      for (let i = 0; i < pts.length - 1; i++) {
        if (distToSegment(x, y, pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1]) < roadClear) return false;
      }
    }
    for (const [ox, oy] of placed) {
      if (Math.hypot(x - ox, y - oy) < 22) return false;
    }
    return true;
  }

  function pickSpot(candidates, pad = 10, roadClear = 11.5) {
    for (const [cx, cy] of candidates) {
      if (isClear(cx, cy, pad, roadClear)) {
        placed.push([cx, cy]);
        return [cx, cy];
      }
    }
    return null;
  }

  const whiteWall = mat(0xe2e8f0, 0.55, 0.12);
  const blueTrim = mat(0x1d4ed8, 0.45, 0.25);
  const concrete = mat(0x94a3b8, 0.90, 0.04);
  const steelFrame = mat(0x475569, 0.45, 0.55);
  const hazardRed = mat(0xdc2626, 0.40, 0.20);
  const glassMat = mat(0x38bdf8, 0.15, 0.60);
  const woodPole = mat(0x6b4c35, 0.90, 0.02);
  const lampGlow = HEADLIGHT_MAT;

  // 1. Dispatch Shack & Pit Entrance Floodlight Tower beside Pit 1
  const pits = layout.pits || [];
  if (pits.length) {
    const [px, py, pw, pl] = pits[0].rect;
    const lp = pits[0].loading_point || [px + pw + 5, py + pl * 0.5];
    const spot = pickSpot([
      [lp[0] + 12, lp[1] + 20],
      [lp[0] + 12, lp[1] - 20],
      [px + pw + 18, py + pl + 14],
      [px + pw + 18, py - 14],
      [px - 18, py + pl * 0.5],
    ], 8, 10.5);
    if (spot) {
      const [sx, sy] = spot;
      const sz = heightAt(sx, sy);
      const shack = new THREE.Group();
      shack.position.copy(toV(sx, sy, sz));
      // Concrete pad + modular site office cabin + blue fascia + tinted windows + radio mast
      shack.add(box(12.0, 0.4, 8.0, concrete, 0, 0.2, 0));
      shack.add(box(9.6, 3.2, 4.6, whiteWall, -0.5, 2.0, 0));
      shack.add(box(10.0, 0.45, 5.0, blueTrim, -0.5, 3.75, 0));
      shack.add(box(5.6, 1.0, 4.7, glassMat, -0.2, 2.2, 0));
      // Pit entrance 4-lamp floodlight tower
      const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.24, 9.5, 8), steelFrame);
      pole.position.set(4.6, 4.8, -2.4);
      shack.add(pole);
      shack.add(box(0.5, 0.6, 2.2, steelFrame, 4.6, 9.6, -2.4));
      shack.add(box(0.25, 0.45, 1.9, lampGlow, 4.3, 9.55, -2.4));
      const tag = label('Dispatch & Scale', 'label label-facility');
      tag.position.set(0, 6.2, 0);
      shack.add(tag);
      g.add(shack);
    }
  }

  // 2. Fuel Farm (Bunded Diesel Tanks) & Heavy-Equipment Maintenance Bay
  if (pits.length || (layout.plants || []).length) {
    const refRect = (layout.plants && layout.plants[0]?.rect) || pits[0].rect;
    const [rx, ry, rw, rl] = refRect;
    const spot = pickSpot([
      [rx - 26, ry - 22],
      [rx + rw + 26, ry - 22],
      [rx - 26, ry + rl + 22],
      [rx + rw + 26, ry + rl + 22],
      [rx + rw * 0.5, ry - 28],
    ], 11, 11.5);
    if (spot) {
      const [fx, fy] = spot;
      const fz = heightAt(fx, fy);
      const bay = new THREE.Group();
      bay.position.copy(toV(fx, fy, fz));
      // Concrete apron + open-front heavy workshop shelter
      bay.add(box(20.0, 0.45, 14.0, concrete, 0, 0.22, 0));
      bay.add(box(10.5, 6.5, 9.5, steelFrame, -4.2, 3.6, -1.2));
      bay.add(box(11.2, 0.55, 10.2, blueTrim, -4.2, 7.05, -1.2));
      // Concrete containment bund + twin horizontal cylindrical diesel tanks with red bands
      bay.add(box(7.8, 1.0, 9.0, concrete, 5.2, 0.7, -1.0));
      for (const tz of [-2.8, 0.8]) {
        const tank = new THREE.Mesh(new THREE.CylinderGeometry(1.3, 1.3, 6.4, 14), whiteWall);
        tank.rotation.z = Math.PI / 2;
        tank.position.set(5.2, 2.35, tz);
        bay.add(tank);
        const stripe = new THREE.Mesh(new THREE.CylinderGeometry(1.33, 1.33, 0.9, 14), hazardRed);
        stripe.rotation.z = Math.PI / 2;
        stripe.position.set(5.2, 2.35, tz);
        bay.add(stripe);
      }
      const tag = label('Fuel Farm & Workshop', 'label label-facility');
      tag.position.set(0, 9.2, 0);
      bay.add(tag);
      g.add(bay);
    }
  }

  // 3. Electrical Substation & Overhead Power Poles feeding Processing Plant 1
  const plants = layout.plants || [];
  if (plants.length) {
    const [px, py, pw, plLen] = plants[0].rect;
    const spot = pickSpot([
      [px + pw * 0.5, py + plLen + 16],
      [px + pw + 18, py + plLen * 0.5],
      [px - 18, py + plLen * 0.5],
      [px + pw * 0.5, py - 16],
    ], 8, 9.5);
    if (spot) {
      const [ex, ey] = spot;
      const ez = heightAt(ex, ey);
      const sub = new THREE.Group();
      sub.position.copy(toV(ex, ey, ez));
      sub.add(box(13.0, 0.4, 9.0, concrete, 0, 0.2, 0));
      // Twin step-down power transformers + ceramic insulator bushings + steel gantry
      for (const tx of [-3.0, 2.6]) {
        sub.add(box(3.4, 3.0, 2.6, steelFrame, tx, 1.9, 0));
        for (const bx of [-0.9, 0, 0.9]) {
          const ins = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.22, 1.4, 8), whiteWall);
          ins.position.set(tx + bx, 4.1, 0);
          sub.add(ins);
        }
      }
      // 3 utility power poles stepping cleanly north/outward toward the diorama edge
      const stepDirY = (ey + 45 < maxY - 12) ? 1 : -1;
      const wirePtsA = [], wirePtsB = [];
      for (let pi = 0; pi < 3; pi++) {
        const ux = ex;
        const uy = ey + stepDirY * (14 + pi * 24);
        if (uy < 10 || uy > maxY - 10) break;
        const uz = heightAt(ux, uy);
        const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.30, 10.0, 8), woodPole);
        pole.position.copy(toV(ux, uy, uz + 5.0));
        g.add(pole);
        const cross = box(3.6, 0.25, 0.25, woodPole, ux, (uz + 9.4) - S.zRef, -uy);
        g.add(cross);
        wirePtsA.push(toV(ux - 1.4, uy, uz + 9.5));
        wirePtsB.push(toV(ux + 1.4, uy, uz + 9.5));
      }
      if (wirePtsA.length >= 2) {
        const lineMat = new THREE.LineBasicMaterial({ color: 0x1e293b });
        g.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(wirePtsA), lineMat));
        g.add(new THREE.Line(new THREE.BufferGeometry().setFromPoints(wirePtsB), lineMat));
      }
      const tag = label('Substation', 'label label-facility');
      tag.position.set(0, 6.2, 0);
      sub.add(tag);
      g.add(sub);
    }
  }

  // 4. Roadside Reflective Safety Delineator Posts along outer haul road shoulders (batched into 2 InstancedMeshes for laptop GPU 30+ fps!)
  const postPositions = [];
  for (const pts of roads) {
    if (!pts || pts.length < 2) continue;
    for (let k = 0; k < pts.length - 1; k++) {
      const [x0, y0] = pts[k], [x1, y1] = pts[k + 1];
      const len = Math.hypot(x1 - x0, y1 - y0);
      if (len < 24) continue;
      const ux = (x1 - x0) / len, uy = (y1 - y0) / len;
      const nx = -uy, ny = ux;
      const nPosts = Math.min(8, Math.floor((len - 16) / 28) + 1);
      for (let pi = 0; pi < nPosts; pi++) {
        const frac = (pi + 1) / (nPosts + 1);
        const mx = x0 + (x1 - x0) * frac;
        const my = y0 + (y1 - y0) * frac;
        for (const side of [-1, 1]) {
          const px = mx + nx * side * 6.8;
          const py = my + ny * side * 6.8;
          if (px < 4 || px > maxX - 4 || py < 4 || py > maxY - 4) continue;
          let inside = false;
          for (const [rx, ry, rw, rl] of rects) {
            if (px >= rx - 2 && px <= rx + rw + 2 && py >= ry - 2 && py <= ry + rl + 2) { inside = true; break; }
          }
          if (inside) continue;
          postPositions.push([px, py, heightAt(px, py)]);
        }
      }
    }
  }
  if (postPositions.length > 0) {
    const postMat = mat(0xf8fafc, 0.45, 0.10);
    const reflMat = mat(0xf59e0b, 0.25, 0.20);
    const postGeo = new THREE.CylinderGeometry(0.11, 0.13, 1.35, 6);
    const reflGeo = new THREE.CylinderGeometry(0.13, 0.13, 0.28, 6);
    const postsIM = new THREE.InstancedMesh(postGeo, postMat, postPositions.length);
    const reflsIM = new THREE.InstancedMesh(reflGeo, reflMat, postPositions.length);
    const dummy = new THREE.Object3D();
    for (let i = 0; i < postPositions.length; i++) {
      const [px, py, pz] = postPositions[i];
      dummy.position.copy(toV(px, py, pz + 0.68));
      dummy.updateMatrix();
      postsIM.setMatrixAt(i, dummy.matrix);
      dummy.position.copy(toV(px, py, pz + 1.15));
      dummy.updateMatrix();
      reflsIM.setMatrixAt(i, dummy.matrix);
    }
    postsIM.instanceMatrix.needsUpdate = true;
    reflsIM.instanceMatrix.needsUpdate = true;
    g.add(postsIM);
    g.add(reflsIM);
  }
}

function makeWaterTruck() {
  // Mine haul-road dust-suppression water cart (WT1) facing +X with rear spray bar & translucent mist fan
  const g = new THREE.Group();
  const whiteMat = mat(0xf1f5f9, 0.32, 0.16);
  const blueStripeMat = mat(0x0284c7, 0.35, 0.22);
  const mistMat = new THREE.MeshBasicMaterial({ color: 0xe0f2fe, transparent: true, opacity: 0.42, side: THREE.DoubleSide, depthWrite: false });
  g.add(box(8.0, 0.85, 3.8, DARK, 0, 1.35, 0));
  for (const [x, z] of [[2.7, 2.0], [2.7, -2.0], [-2.5, 2.0], [-2.5, -2.0]]) {
    const w = new THREE.Mesh(new THREE.CylinderGeometry(1.15, 1.15, 0.8, 14), DARK);
    w.rotation.x = Math.PI / 2;
    w.position.set(x, 1.15, z);
    w.castShadow = true;
    g.add(w);
  }
  g.add(box(2.1, 2.0, 3.8, whiteMat, 2.8, 2.75, 0));
  g.add(box(1.5, 1.2, 2.6, GREY, 2.8, 4.15, 0));
  g.add(box(0.2, 0.36, 0.55, HEADLIGHT_MAT, 3.9, 2.25, -1.2));
  g.add(box(0.2, 0.36, 0.55, HEADLIGHT_MAT, 3.9, 2.25, 1.2));
  addSafetyBeacon(g, 2.8, 4.95, 0);
  // Cylindrical pressurized water tank with blue hazard band
  const tank = new THREE.Mesh(new THREE.CylinderGeometry(1.55, 1.55, 5.2, 16), whiteMat);
  tank.rotation.z = Math.PI / 2;
  tank.position.set(-1.1, 3.15, 0);
  tank.castShadow = true;
  g.add(tank);
  const band = new THREE.Mesh(new THREE.CylinderGeometry(1.58, 1.58, 1.1, 16), blueStripeMat);
  band.rotation.z = Math.PI / 2;
  band.position.set(-1.1, 3.15, 0);
  g.add(band);
  // Rear spray bar + translucent fan of water mist
  g.add(box(0.3, 0.25, 4.6, GREY, -4.1, 1.45, 0));
  const sprayFan = new THREE.Mesh(new THREE.ConeGeometry(4.2, 5.8, 12, 1, true), mistMat);
  sprayFan.rotation.z = -Math.PI / 2.25;
  sprayFan.position.set(-6.8, 0.9, 0);
  sprayFan.visible = false;
  g.add(sprayFan);
  const tag = label('WT1', 'label label-facility');
  tag.position.set(0, 6.8, 0);
  g.add(tag);
  return { obj: g, sprayFan };
}

function makeBlastDrillRig() {
  // Tracked rotary blast-hole drill rig (DR1) working on pit bench ahead of blasting
  const g = new THREE.Group();
  const trackMat = mat(0x1f2937, 0.85, 0.15);
  const steelMat = mat(0x64748b, 0.42, 0.55);
  const mastMat = mat(0xd97706, 0.42, 0.30);
  for (const tz of [-1.45, 1.45]) {
    g.add(box(5.0, 0.95, 0.75, trackMat, 0, 0.48, tz));
  }
  g.add(box(4.8, 1.5, 2.5, YELLOW, -0.3, 1.65, 0));
  g.add(box(1.9, 1.6, 2.0, GREY, 1.5, 2.95, 0.4));
  addSafetyBeacon(g, 1.5, 3.95, 0.4);
  // Tall vertical rotary lattice mast at rear/drill end
  g.add(box(0.42, 12.5, 0.42, mastMat, -2.4, 6.8, -0.75));
  g.add(box(0.42, 12.5, 0.42, mastMat, -2.4, 6.8, 0.75));
  g.add(box(0.35, 0.45, 1.9, mastMat, -2.4, 13.0, 0));
  // Rotating drill string rod & sliding rotary drive head
  const drillRod = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.16, 11.5, 8), steelMat);
  drillRod.position.set(-2.4, 5.8, 0);
  g.add(drillRod);
  const rotaryHead = box(1.0, 1.1, 1.1, YELLOW, -2.4, 9.5, 0);
  g.add(rotaryHead);
  // Subtle rock-chip dust collar at the drill bit
  const collarDust = new THREE.Mesh(new THREE.CylinderGeometry(0.95, 1.4, 0.7, 10), DUST_PUFF_MAT.clone());
  collarDust.position.set(-2.4, 0.35, 0);
  collarDust.visible = false;
  g.add(collarDust);
  const tag = label('DR1', 'label label-facility');
  tag.position.set(0, 14.5, 0);
  g.add(tag);
  return { obj: g, drillRod, rotaryHead, collarDust };
}

function makeDozer(loadMat) {
  // Large mining crawler dozer (CAT D11 class) facing +X, spreading dumped lifts
  const g = new THREE.Group();
  const trackMat = mat(0x1f2937);
  const steelMat = mat(0x475569);
  // Twin steel crawler tracks
  for (const tz of [-1.8, 1.8]) {
    g.add(box(5.4, 1.1, 0.9, trackMat, 0, 0.55, tz));
    g.add(box(4.8, 0.45, 0.7, YELLOW, 0, 1.15, tz));
  }
  // Main chassis, hood, cab, exhaust stack, rear single-shank ripper + roof safety beacon
  g.add(box(4.6, 1.4, 2.8, YELLOW, -0.1, 1.6, 0));
  g.add(box(2.2, 1.5, 2.2, GREY, -0.7, 2.95, 0));
  g.add(box(2.3, 0.25, 2.3, YELLOW, -0.7, 3.8, 0));
  addSafetyBeacon(g, -0.7, 4.12, 0);
  const stack = new THREE.Mesh(new THREE.CylinderGeometry(0.14, 0.14, 1.6, 8), trackMat);
  stack.position.set(1.2, 3.0, 0.6);
  g.add(stack);
  g.add(box(0.8, 1.3, 0.45, steelMat, -2.8, 0.9, 0));

  // Pivoting hydraulic push arms & curved SU-blade at front (+X)
  const bladePivot = new THREE.Group();
  bladePivot.position.set(0.8, 1.0, 0);
  bladePivot.add(box(2.4, 0.3, 0.3, YELLOW, 1.2, 0.0, -2.1));
  bladePivot.add(box(2.4, 0.3, 0.3, YELLOW, 1.2, 0.0, 2.1));
  bladePivot.add(box(0.55, 2.1, 5.4, YELLOW, 2.6, 0.45, 0));
  bladePivot.add(box(0.35, 0.35, 5.5, steelMat, 2.85, -0.45, 0));
  // Dynamic material wedge pushed in front of the blade
  const wedge = new THREE.Mesh(new THREE.ConeGeometry(2.1, 1.7, 8), loadMat || WASTE_LOAD);
  wedge.scale.set(0.75, 1.0, 1.8);
  wedge.position.set(3.7, 0.05, 0);
  wedge.visible = false;
  bladePivot.add(wedge);
  g.add(bladePivot);

  return { obj: g, bladePivot, wedge };
}

function makeWheelLoader(loadMat = ORE_LOAD) {
  // Large mining front-end wheel loader (CAT 992 class) facing +X, feeding ore to reclaim hopper
  const g = new THREE.Group();
  const tyreMat = mat(0x1e242b);
  const rimMat = mat(0xf2b632);
  const steelMat = mat(0x475569);
  // Chassis & 4 oversized mining tyres
  g.add(box(7.2, 1.1, 3.0, YELLOW, -0.4, 1.7, 0));
  for (const [wx, wz] of [[2.1, 1.9], [2.1, -1.9], [-2.5, 1.9], [-2.5, -1.9]]) {
    const tyre = new THREE.Mesh(new THREE.CylinderGeometry(1.45, 1.45, 0.95, 16), tyreMat);
    tyre.rotation.x = Math.PI / 2;
    tyre.position.set(wx, 1.45, wz);
    g.add(tyre);
    const rim = new THREE.Mesh(new THREE.CylinderGeometry(0.68, 0.68, 1.0, 12), rimMat);
    rim.rotation.x = Math.PI / 2;
    rim.position.set(wx, 1.45, wz);
    g.add(rim);
  }
  // Rear engine house, counterweight & operator cab + roof safety beacon
  g.add(box(3.4, 2.0, 3.1, YELLOW, -2.3, 3.0, 0));
  g.add(box(2.0, 1.7, 2.2, GREY, 0.3, 3.5, 0));
  g.add(box(2.1, 0.25, 2.3, YELLOW, 0.3, 4.45, 0));
  addSafetyBeacon(g, 0.3, 4.78, 0);

  // Pivoting lift boom arms (+X)
  const boomPivot = new THREE.Group();
  boomPivot.position.set(1.2, 2.6, 0);
  boomPivot.add(box(4.6, 0.48, 0.38, YELLOW, 2.3, 0, -1.25));
  boomPivot.add(box(4.6, 0.48, 0.38, YELLOW, 2.3, 0, 1.25));
  boomPivot.add(box(0.55, 0.55, 2.6, steelMat, 2.4, 0, 0));

  // Articulated front rock bucket at tip of boom
  const bucketPivot = new THREE.Group();
  bucketPivot.position.set(4.6, 0, 0);
  bucketPivot.add(box(2.2, 0.32, 4.2, steelMat, 1.1, -0.75, 0)); // floor
  bucketPivot.add(box(0.32, 1.9, 4.2, steelMat, 0.1, 0.05, 0));  // backplate
  bucketPivot.add(box(2.1, 1.6, 0.28, steelMat, 1.0, 0.0, -2.0));
  bucketPivot.add(box(2.1, 1.6, 0.28, steelMat, 1.0, 0.0, 2.0));
  const bucketLoad = new THREE.Mesh(new THREE.BoxGeometry(1.8, 1.15, 3.6), loadMat);
  bucketLoad.position.set(1.1, 0.05, 0);
  bucketLoad.visible = false;
  bucketPivot.add(bucketLoad);
  boomPivot.add(bucketPivot);
  g.add(boomPivot);

  // Pouring chunks falling from bucket
  const pourStream = new THREE.Group();
  pourStream.visible = false;
  const pourChunks = [];
  for (let i = 0; i < 6; i++) {
    const ch = new THREE.Mesh(new THREE.BoxGeometry(0.6, 0.55, 0.6), loadMat);
    ch.position.set((i % 2 - 0.5) * 0.5, -i * 0.4, ((i % 3) - 1) * 1.0);
    pourStream.add(ch);
    pourChunks.push(ch);
  }
  g.add(pourStream);

  return { obj: g, boomPivot, bucketPivot, bucketLoad, pourStream, pourChunks };
}

const EX_SHOULDER_R = 1.8;
const EX_SHOULDER_Y = 3.4;
const EX_BOOM_LEN = 7.2;
const EX_STICK_LEN = 5.4;

function solveExcavatorIK(rTarget, yTarget) {
  const dx = rTarget - EX_SHOULDER_R;
  const dy = yTarget - EX_SHOULDER_Y;
  const minD = Math.abs(EX_BOOM_LEN - EX_STICK_LEN) + 0.3;
  const maxD = EX_BOOM_LEN + EX_STICK_LEN - 0.15;
  const dist = Math.min(maxD, Math.max(minD, Math.hypot(dx, dy)));
  const baseAngle = Math.atan2(dy, dx);
  const cosAlpha = Math.min(1, Math.max(-1,
    (EX_BOOM_LEN * EX_BOOM_LEN + dist * dist - EX_STICK_LEN * EX_STICK_LEN) / (2 * EX_BOOM_LEN * dist)));
  const cosBeta = Math.min(1, Math.max(-1,
    (EX_BOOM_LEN * EX_BOOM_LEN + EX_STICK_LEN * EX_STICK_LEN - dist * dist) / (2 * EX_BOOM_LEN * EX_STICK_LEN)));
  const boomAngle = baseAngle + Math.acos(cosAlpha);
  const stickAngle = -(Math.PI - Math.acos(cosBeta));
  return { boomAngle, stickAngle };
}

function makeExcavator(id = 1) {
  const g = new THREE.Group();
  // Undercarriage tracks + slew ring
  g.add(box(7.0, 1.4, 1.6, DARK, 0, 0.7, 2.4));
  g.add(box(7.0, 1.4, 1.6, DARK, 0, 0.7, -2.4));
  g.add(box(5.0, 0.8, 3.2, GREY, 0, 1.6, 0));

  // Revolving upper house + cab
  const upper = new THREE.Group();
  upper.position.y = 2.0;
  upper.add(box(6.4, 2.6, 4.6, YELLOW, -0.9, 1.3, 0));
  upper.add(box(1.4, 2.2, 4.4, DARK, -3.9, 1.2, 0)); // counterweight
  upper.add(box(2.2, 2.1, 1.8, GREY, 1.2, 3.2, 1.4)); // operator cab
  addSafetyBeacon(upper, 1.2, 4.46, 1.4);

  // Articulated boom -> stick -> bucket hierarchy
  const boomPivot = new THREE.Group();
  boomPivot.position.set(EX_SHOULDER_R, EX_SHOULDER_Y - 2.0, 0);
  boomPivot.add(box(EX_BOOM_LEN, 1.1, 1.1, YELLOW, EX_BOOM_LEN * 0.5, 0, 0));
  boomPivot.add(box(3.4, 0.45, 0.45, GREY, 2.0, 0.75, 0)); // hydraulic ram accent

  const stickPivot = new THREE.Group();
  stickPivot.position.set(EX_BOOM_LEN, 0, 0);
  stickPivot.add(box(EX_STICK_LEN, 0.85, 0.85, YELLOW, EX_STICK_LEN * 0.5, 0, 0));

  const bucketPivot = new THREE.Group();
  bucketPivot.position.set(EX_STICK_LEN, 0, 0);
  // Open scoop bucket geometry
  bucketPivot.add(box(2.0, 0.32, 2.5, DARK, 1.0, -0.95, 0));  // floor
  bucketPivot.add(box(0.32, 1.7, 2.5, DARK, 0.15, -0.15, 0)); // back wall
  bucketPivot.add(box(1.8, 1.4, 0.25, DARK, 0.9, -0.25, 1.15)); // left cheek
  bucketPivot.add(box(1.8, 1.4, 0.25, DARK, 0.9, -0.25, -1.15)); // right cheek
  const bucketLoad = box(1.5, 1.1, 2.0, WASTE_LOAD, 1.0, -0.2, 0);
  bucketLoad.visible = false;
  bucketPivot.add(bucketLoad);

  // Falling rock/ore stream visible right beneath bucket while dumping into truck bed
  const dumpStream = new THREE.Group();
  const streamChunks = [];
  for (let i = 0; i < 4; i++) {
    const ch = new THREE.Mesh(new THREE.BoxGeometry(0.65, 0.65, 0.75), WASTE_LOAD);
    ch.position.set((i % 2 ? 0.35 : -0.35), -i * 0.65, (i < 2 ? 0.35 : -0.35));
    dumpStream.add(ch);
    streamChunks.push(ch);
  }
  dumpStream.visible = false;
  g.add(dumpStream);

  stickPivot.add(bucketPivot);
  boomPivot.add(stickPivot);
  upper.add(boomPivot);
  g.add(upper);

  g.userData.upper = upper;
  g.userData.boomPivot = boomPivot;
  g.userData.stickPivot = stickPivot;
  g.userData.bucketPivot = bucketPivot;
  g.userData.bucketLoad = bucketLoad;
  g.userData.dumpStream = dumpStream;
  g.userData.streamChunks = streamChunks;
  g.userData.animPhase = 0;
  g.userData.lastSimTime = null;

  const rest = solveExcavatorIK(8.5, 4.5);
  boomPivot.rotation.z = rest.boomAngle;
  stickPivot.rotation.z = rest.stickAngle;
  bucketPivot.rotation.z = -0.3;

  const tag = label(`EX${id}`);
  tag.position.set(0, 10.5, 0);
  g.add(tag);
  scene.add(g);
  return { id, obj: g, target: null };
}

function removeExcavator() {
  for (const ex of S.excavators.values()) {
    removeGroup(ex.obj, false);
  }
  S.excavators.clear();
  S.excavator = null;
}

function clearTopsoilCrew() {
  for (const d of S.topsoilDozers.values()) removeGroup(d.obj, false);
  S.topsoilDozers.clear();
  if (S.topsoilLoader) {
    removeGroup(S.topsoilLoader.obj, false);
    S.topsoilLoader = null;
  }
  for (const t of S.topsoilTrucks.values()) removeGroup(t.obj, false);
  S.topsoilTrucks.clear();
  if (S.topsoilWindrow) {
    removeGroup(S.topsoilWindrow.obj, false);
    S.topsoilWindrow = null;
  }
}

function clearEquipment() {
  for (const t of S.trucks.values()) removeGroup(t.obj, false);
  S.trucks.clear();
  removeExcavator();
  clearTopsoilCrew();
  S.wasTopsoilStripping = false;
}

function updateTopsoilCrewTargets(ops) {
  S.topsoilOpsActive = Boolean(ops && ops.active);
  if (!ops || !ops.active) {
    const finishedNow = S.wasTopsoilStripping && Boolean(S.lastReadiness?.topsoil_stripped);
    clearTopsoilCrew();
    S.wasTopsoilStripping = false;
    if (finishedNow) {
      highlightSequenceButton('btn-strip-ob');
      log('Topsoil stripping complete! All organic soil saved to Topsoil Pile (0 kg explosives). Next (Step 2/3): Click "Free-Dig OB" to release Bench 1 overburden.');
    }
    return;
  }
  S.wasTopsoilStripping = true;

  // 1. Topsoil bulldozers pushing organic soil toward the loader
  const seenDz = new Set();
  for (const dz of (ops.dozers || [])) {
    seenDz.add(dz.id);
    if (!S.topsoilDozers.has(dz.id)) {
      const m = makeDozer(TOPSOIL_LOAD);
      const tag = label(`TS-DZ${dz.id}`);
      tag.position.set(0, 6.0, 0);
      m.obj.add(tag);
      scene.add(m.obj);
      S.topsoilDozers.set(dz.id, { ...m, target: dz });
    } else {
      S.topsoilDozers.get(dz.id).target = dz;
    }
  }
  for (const [id, d] of S.topsoilDozers) {
    if (!seenDz.has(id)) {
      removeGroup(d.obj, false);
      S.topsoilDozers.delete(id);
    }
  }

  // 1b. Growing/shrinking dark-brown organic topsoil windrow pile built by the bulldozers
  if (ops.windrow) {
    const w = ops.windrow;
    if (!S.topsoilWindrow) {
      const wg = new THREE.Group();
      const ridge = new THREE.Group();
      for (const [ox, oz, r, h] of [[0, 0, 3.6, 2.2], [0.4, -3.4, 2.8, 1.8], [-0.4, 3.4, 2.8, 1.8]]) {
        const cone = new THREE.Mesh(new THREE.ConeGeometry(r, h, 10), TOPSOIL_LOAD);
        cone.position.set(ox, h * 0.45, oz);
        ridge.add(cone);
      }
      wg.add(ridge);
      const wTag = label('Windrow', 'label label-facility');
      wTag.position.set(0, 4.2, 0);
      wg.add(wTag);
      scene.add(wg);
      S.topsoilWindrow = { obj: wg, ridge, tag: wTag };
    }
    const wr = S.topsoilWindrow;
    const wz = S.heights ? heightAt(w.x, w.y) : w.z;
    wr.obj.position.copy(toV(w.x, w.y, wz));
    wr.obj.rotation.y = w.heading || 0;
    const hasSoil = Number(w.tonnes || 0) > 0.5;
    wr.obj.visible = hasSoil;
    if (hasSoil) {
      const sc = Math.min(1.75, Math.max(0.35, Math.cbrt(Number(w.tonnes) / 75.0)));
      wr.ridge.scale.set(sc, sc, sc * 1.2);
      if (wr.tag.element) wr.tag.element.textContent = `Windrow (${fmt(w.tonnes)} t)`;
    }
  }

  // 2. Topsoil front-end wheel loader loading topsoil trucks
  if (ops.loader) {
    if (!S.topsoilLoader) {
      const ld = makeWheelLoader(TOPSOIL_LOAD);
      const tag = label('TS-LD1');
      tag.position.set(0, 6.8, 0);
      ld.obj.add(tag);
      scene.add(ld.obj);
      S.topsoilLoader = { ...ld, target: ops.loader, phase: 0 };
    } else {
      S.topsoilLoader.target = ops.loader;
    }
  }

  // 3. Topsoil haul trucks hauling dark organic soil to Topsoil Pile
  const seenTr = new Set();
  for (const t of (ops.trucks || [])) {
    seenTr.add(t.id);
    if (!S.topsoilTrucks.has(t.id)) {
      const tr = makeTruck(t.id, 'TS-T');
      tr.obj.scale.setScalar(0.86);
      S.topsoilTrucks.set(t.id, tr);
    }
    const tr = S.topsoilTrucks.get(t.id);
    tr.target = t;
    tr.obj.userData.load.visible = t.payload_t > 0;
    tr.obj.userData.load.material = TOPSOIL_LOAD;
    tr.obj.userData.load.scale.y = Math.max(0.15, Math.min(t.payload_t / 40, 1.0));
    if (!tr.obj.userData.placed) moveToward(tr, 1.0, true);
  }
  for (const [id, tr] of S.topsoilTrucks) {
    if (!seenTr.has(id)) {
      removeGroup(tr.obj, false);
      S.topsoilTrucks.delete(id);
    }
  }
}

function setTargets(state) {
  const seen = new Set();
  for (const t of state.trucks) {
    seen.add(t.id);
    if (!S.trucks.has(t.id)) S.trucks.set(t.id, makeTruck(t.id));
    const tr = S.trucks.get(t.id);
    const prevState = tr.target?.state;
    tr.target = t;
    tr.obj.userData.load.visible = t.payload_t > 0;
    tr.obj.userData.load.material = t.material === 'ore'
      ? ORE_LOAD
      : (t.material === 'paf' ? PAF_LOAD : WASTE_LOAD);
    tr.obj.userData.load.scale.y = Math.max(0.15, Math.min(t.payload_t / 90, 1.1));
    if (!tr.obj.userData.placed || (t.state === 'dump' && prevState !== 'dump')) {
      moveToward(tr, 1.0, true);
    }
  }
  for (const [id, tr] of S.trucks) {
    if (!seen.has(id)) {
      removeGroup(tr.obj, false);
      S.trucks.delete(id);
    }
  }
  const exList = Array.isArray(state.excavators) && state.excavators.length
    ? state.excavators
    : (state.excavator ? [{ id: 1, slot: 0, ...state.excavator }] : []);
  const seenEx = new Set();
  for (const exData of exList) {
    const eid = Number(exData.id ?? 1);
    seenEx.add(eid);
    if (!S.excavators.has(eid)) S.excavators.set(eid, makeExcavator(eid));
    const exObj = S.excavators.get(eid);
    exObj.target = exData;
    if (!exObj.obj.userData.placed) moveToward(exObj, 1.0, false);
  }
  for (const [eid, ex] of S.excavators) {
    if (!seenEx.has(eid)) {
      removeGroup(ex.obj, false);
      S.excavators.delete(eid);
    }
  }
  S.excavator = S.excavators.get(1) || null;
  updateTopsoilCrewTargets(state.topsoil_ops);
}

function findNearestDumpRamp(x, y, maxDist = 45.0) {
  let best = null;
  let bestD = maxDist;
  for (const r of (S.dumpRamps || [])) {
    const d = Math.min(
      Math.hypot(x - r.tipX, y - r.tipY),
      Math.hypot(x - r.crestX, y - r.crestY),
    );
    if (d < bestD) {
      bestD = d;
      best = r;
    }
  }
  return best;
}

function sampleWallRamp(ramp, distFromStart, laneOffset = 0) {
  const pts = ramp.points;
  const cum = ramp.cumDist;
  const total = ramp.totalLen;
  if (!pts || pts.length < 2 || total <= 1e-6) return null;
  const s = Math.max(0, Math.min(total, distFromStart));
  let idx = 0;
  while (idx < cum.length - 2 && cum[idx + 1] < s) idx++;
  const segLen = Math.max(1e-6, cum[idx + 1] - cum[idx]);
  const f = Math.max(0, Math.min(1, (s - cum[idx]) / segLen));
  const [x1, y1, z1] = pts[idx];
  const [x2, y2, z2] = pts[idx + 1];
  const dx = x2 - x1, dy = y2 - y1;
  const h = Math.max(1e-6, Math.hypot(dx, dy));
  const ux = dx / h, uy = dy / h;
  // Lateral perpendicular (-uy, ux) for separate uphill/downhill lanes on the 12 m wide ramp
  const x = x1 + f * dx - uy * laneOffset;
  const y = y1 + f * dy + ux * laneOffset;
  const z = z1 + f * (z2 - z1);
  const heading = Math.atan2(dy, dx);
  return { x, y, z, heading };
}

function getActivePitWallRamp() {
  if (!S.pitWallRamps || !S.pitWallRamps.size) return null;
  for (const r of S.pitWallRamps.values()) {
    if (r.drop_m > 0.35 && r.totalLen > 1.0) return r;
  }
  return null;
}

function clampAboveGround(vec, pad = 0.22) {
  if (!S.heights) return;
  const gz = heightAt(vec.x, -vec.z);
  const minY = gz + pad - S.zRef;
  if (vec.y < minY) vec.y = minY;
}

function visualGoalForEntity(entity, isTruck) {
  const t = entity.target;
  const goal = toV(t.x, t.y, t.z);
  let desiredHeading = t.heading;

  // Keep excavators planted squarely ON the solid bench/ground surface (zero floating, zero buried)
  if (!isTruck) {
    if (S.heights) {
      goal.y = (heightAt(t.x, t.y) + 0.18) - S.zRef;
    } else {
      clampAboveGround(goal, 0.18);
    }
    return { goal, heading: desiredHeading };
  }

  if (isTruck) {
    // Safety clearance: while a blast plume is active in the pit, hold in-pit trucks outside the rim
    const pit0 = S.lastLayout?.pits?.[0];
    const lp = pit0?.loading_point;
    if (S.blastEffects.length > 0 && lp && (t.in_pit || t.state === 'ramp_down' || t.state === 'spot' || t.state === 'load')) {
      const [px, py, pw, pl] = pit0.rect;
      const ox = lp[0] - (px + pw * 0.5);
      const oy = lp[1] - (py + pl * 0.5);
      const od = Math.hypot(ox, oy) || 1.0;
      const ux = ox / od, uy = oy / od;
      const holdDist = 10.0 + ((t.id % 4) * 7.5);
      const holdX = lp[0] + ux * holdDist;
      const holdY = lp[1] + uy * holdDist;
      const holdZ = S.heights ? heightAt(holdX, holdY) : S.zRef;
      goal.copy(toV(holdX, holdY, holdZ + 0.25));
      clampAboveGround(goal, 0.22);
      entity.obj.userData.wasBlastHeld = true;
      return { goal, heading: Math.atan2(-uy, -ux) };
    }

    // 00. Backend collision-prevention engine (mine/traffic.py): trust exact lane-offset,
    // ramp-following, queued, zero-overlap coordinates directly (only lift onto elevated dump ramps).
    if (t.traffic_resolved) {
      if (t.material !== 'topsoil' && t.state === 'dump') {
        const ramp = findNearestDumpRamp(t.x, t.y, 55.0);
        if (ramp) {
          const bayPattern = [0, -1, 1, -2, 2, -3, 3];
          const step = Math.min(9.0, Math.max(7.2, ramp.maxLat));
          const sameDump = [];
          for (const [tid, trObj] of S.trucks) {
            if (trObj.target && trObj.target.state === 'dump' &&
                Math.hypot(trObj.target.x - t.x, trObj.target.y - t.y) < 35.0) {
              sameDump.push(tid);
            }
          }
          sameDump.sort((a, b) => a - b);
          const rank = Math.max(0, sameDump.indexOf(t.id));
          const bayLat = (bayPattern[rank % bayPattern.length] || 0) * step;
          const bx = ramp.crestX - ramp.ux * 5.6 + ramp.lx * bayLat;
          const by = ramp.crestY - ramp.uy * 5.6 + ramp.ly * bayLat;
          goal.copy(toV(bx, by, ramp.topZ + 0.35));
          clampAboveGround(goal, 0.22);
          return { goal, heading: ramp.rampYaw + Math.PI };
        }
      }
      if (t.material !== 'topsoil' && (t.state === 'haul' || t.state === 'return')) {
        const ramp = findNearestDumpRamp(t.x, t.y, 22.0);
        if (ramp) {
          const dTip = Math.hypot(t.x - ramp.tipX, t.y - ramp.tipY);
          if (dTip < 22.0) {
            const frac = Math.max(0, Math.min(1, 1.0 - dTip / 22.0));
            const laneShift = t.state === 'haul' ? -2.8 : 2.8;
            const rx = ramp.startX + ramp.ux * (ramp.rampLen * frac) + ramp.lx * laneShift;
            const ry = ramp.startY + ramp.uy * (ramp.rampLen * frac) + ramp.ly * laneShift;
            let rz = ramp.roadZ + (ramp.topZ - ramp.roadZ) * frac;
            if (Array.isArray(ramp.rampPts) && ramp.rampPts.length >= 2) {
              const fIdx = frac * (ramp.rampPts.length - 1);
              const i0 = Math.min(ramp.rampPts.length - 2, Math.floor(fIdx));
              const tSeg = fIdx - i0;
              rz = ramp.rampPts[i0].z + (ramp.rampPts[i0 + 1].z - ramp.rampPts[i0].z) * tSeg;
            }
            goal.copy(toV(rx, ry, rz + 0.35));
            clampAboveGround(goal, 0.22);
            return { goal, heading: t.state === 'haul' ? ramp.rampYaw : (ramp.rampYaw + Math.PI) };
          }
        }
      }
      const zPad = t.on_elevated_ramp ? 0.35 : 0.22;
      goal.copy(toV(t.x, t.y, t.z + zPad));
      clampAboveGround(goal, 0.22);
      return { goal, heading: desiredHeading };
    }

    // 0. In-pit wide wall-hugging spiral ramp (ramp_down, ramp_up, and in-pit queue — never cut through solid walls!)
    const pitRamp = getActivePitWallRamp();
    if (pitRamp && (t.state === 'ramp_down' || t.state === 'ramp_up' || (t.state === 'queue' && t.in_pit))) {
      const laneHalf = Math.min(1.5, pitRamp.width_m * 0.13);
      if (t.state === 'ramp_down') {
        const frac = Number(t.ramp_frac ?? 0);
        const sp = sampleWallRamp(pitRamp, frac * pitRamp.totalLen, laneHalf);
        if (sp) {
          goal.copy(toV(sp.x, sp.y, sp.z + 0.35));
          clampAboveGround(goal, 0.22);
          return { goal, heading: sp.heading };
        }
      } else if (t.state === 'ramp_up') {
        const frac = Number(t.ramp_frac ?? 0);
        const sp = sampleWallRamp(pitRamp, (1.0 - frac) * pitRamp.totalLen, -laneHalf);
        if (sp) {
          goal.copy(toV(sp.x, sp.y, sp.z + 0.35));
          clampAboveGround(goal, 0.22);
          return { goal, heading: sp.heading + Math.PI };
        }
      } else if (t.state === 'queue' && t.in_pit) {
        const rank = Number(t.queue_rank ?? 0);
        const backDist = (rank + 1) * 15.5;
        if (backDist <= pitRamp.totalLen - 6.0) {
          const sp = sampleWallRamp(pitRamp, pitRamp.totalLen - backDist, laneHalf);
          if (sp) {
            goal.copy(toV(sp.x, sp.y, sp.z + 0.35));
            clampAboveGround(goal, 0.22);
            return { goal, heading: sp.heading };
          }
        } else if (lp && pit0) {
          // Overflow queued trucks hold cleanly outside the pit rim along the portal approach (never cut diagonally through pit walls!)
          const [px, py, pw, pl] = pit0.rect;
          const ox = lp[0] - (px + pw * 0.5);
          const oy = lp[1] - (py + pl * 0.5);
          const od = Math.hypot(ox, oy) || 1.0;
          const ux = ox / od, uy = oy / od;
          const overflow = Math.max(0, backDist - pitRamp.totalLen);
          const holdX = lp[0] + ux * (8.0 + overflow * 0.75);
          const holdY = lp[1] + uy * (8.0 + overflow * 0.75);
          const holdZ = S.heights ? heightAt(holdX, holdY) : S.zRef;
          goal.copy(toV(holdX, holdY, holdZ + 0.25));
          clampAboveGround(goal, 0.22);
          return { goal, heading: Math.atan2(-uy, -ux) };
        }
      }
    }

    // 1. In-pit excavator loading & queue spacing on flat bench working pad
    if (S.excavators.size) {
      const slotId = Number(t.excavator_slot ?? 0) + 1;
      const exObj = S.excavators.get(slotId) || S.excavator;
      const ex = exObj && exObj.target;
      if (ex) {
        const dEx = Math.hypot(t.x - ex.x, t.y - ex.y);
        if ((t.state === 'spot' || t.state === 'load') && dEx < 6.0) {
          const offset = 11.2;
          goal.x += offset * Math.cos(t.heading);
          goal.z -= offset * Math.sin(t.heading);
          if (S.heights) {
            goal.y = (heightAt(goal.x, -goal.z) + 0.25) - S.zRef;
          } else if (pitRamp && t.in_pit) {
            goal.y = (Math.max(t.z, pitRamp.floor_z) + 0.32) - S.zRef;
          }
        } else if (t.state === 'queue' && !t.in_pit && dEx > 6.0 && dEx < 60.0) {
          const ux = (t.x - ex.x) / dEx;
          const uy = (t.y - ex.y) / dEx;
          goal.x += 10.5 * ux;
          goal.z -= 10.5 * uy;
        }
      }
    }

    // 1b. Prevent dual-excavator simultaneous dispatches from driving bumper-inside-bumper on haul/return legs
    if (t.state === 'haul' || t.state === 'return') {
      const coMoving = [];
      for (const [tid, trObj] of S.trucks) {
        if (trObj.target && trObj.target.state === t.state &&
            Math.hypot(trObj.target.x - t.x, trObj.target.y - t.y) < 10.0) {
          coMoving.push(tid);
        }
      }
      if (coMoving.length > 1) {
        coMoving.sort((a, b) => a - b);
        const rank = Math.max(0, coMoving.indexOf(t.id));
        if (rank > 0) {
          const gap = rank * 11.5;
          goal.x -= gap * Math.cos(t.heading);
          goal.z += gap * Math.sin(t.heading);
        }
      }
    }

    // 2. Dump/stockpile access ramp climbing & side-by-side multi-bay tipping on top deck
    // (Topsoil trucks drive directly inside Topsoil Pile to strategic back-to-front row-layering coordinates!)
    if (t.material !== 'topsoil' && (t.state === 'dump' || t.state === 'haul' || t.state === 'return')) {
      const ramp = findNearestDumpRamp(t.x, t.y, t.state === 'dump' ? 50.0 : 22.0);
      if (ramp) {
        if (t.state === 'dump') {
          // Stable per-truck tipping bay assignment so concurrent dumpers never swap bays or cross paths
          const bayPattern = [0, -1, 1, -2, 2];
          const step = Math.min(8.8, Math.max(7.2, ramp.maxLat));
          const slotIdx = (Math.max(1, Number(t.id || 1)) - 1) % bayPattern.length;
          const bayLat = bayPattern[slotIdx] * step;
          // Back truck up on top of the active deck so rear tailgate tips onto the open tipping zone
          const bx = ramp.crestX - ramp.ux * 5.6 + ramp.lx * bayLat;
          const by = ramp.crestY - ramp.uy * 5.6 + ramp.ly * bayLat;
          goal.copy(toV(bx, by, ramp.topZ + 0.35));
          desiredHeading = ramp.rampYaw + Math.PI; // cab facing exit ramp, rear tailgate facing dump
        } else {
          // Smoothly climb UP (haul) or descend DOWN (return) the gravel access ramp as truck nears tip_point
          const dTip = Math.hypot(t.x - ramp.tipX, t.y - ramp.tipY);
          if (dTip < 22.0) {
            let frac = Math.max(0, Math.min(1, 1.0 - dTip / 22.0));
            // Enforce longitudinal nose-to-tail separation on dump ramp so trucks never overlap (T3/T1)
            const sameRamp = [];
            for (const [tid, trObj] of S.trucks) {
              if (trObj.target && trObj.target.state === t.state && trObj.target.material !== 'topsoil') {
                const od = Math.hypot(trObj.target.x - ramp.tipX, trObj.target.y - ramp.tipY);
                if (od < 22.0 && Math.abs(od - dTip) < 11.0) sameRamp.push(tid);
              }
            }
            if (sameRamp.length > 1) {
              sameRamp.sort((a, b) => a - b);
              const rRank = Math.max(0, sameRamp.indexOf(t.id));
              if (rRank > 0) frac = Math.max(0, frac - rRank * 0.36);
            }
            const laneShift = t.state === 'haul' ? -2.6 : 2.6; // keep loaded & empty trucks in separate ramp lanes
            const rx = ramp.startX + ramp.ux * (ramp.rampLen * frac) + ramp.lx * laneShift;
            const ry = ramp.startY + ramp.uy * (ramp.rampLen * frac) + ramp.ly * laneShift;
            let rz = ramp.roadZ + (ramp.topZ - ramp.roadZ) * frac;
            if (Array.isArray(ramp.rampPts) && ramp.rampPts.length >= 2) {
              const fIdx = frac * (ramp.rampPts.length - 1);
              const i0 = Math.min(ramp.rampPts.length - 2, Math.floor(fIdx));
              const tSeg = fIdx - i0;
              rz = ramp.rampPts[i0].z + (ramp.rampPts[i0 + 1].z - ramp.rampPts[i0].z) * tSeg;
            }
            goal.copy(toV(rx, ry, rz + 0.35));
            desiredHeading = t.state === 'haul' ? ramp.rampYaw : (ramp.rampYaw + Math.PI);
          }
        }
      } else if (t.state === 'dump') {
        // Fallback side-by-side separation so concurrent dumping trucks never stack even off-ramp
        const nearby = [];
        for (const [tid, trObj] of S.trucks) {
          if (trObj.target && trObj.target.state === 'dump' &&
              Math.hypot(trObj.target.x - t.x, trObj.target.y - t.y) < 12.0) {
            nearby.push(tid);
          }
        }
        nearby.sort((a, b) => a - b);
        const rank = Math.max(0, nearby.indexOf(t.id));
        const bayPattern = [0, -1, 1, -2, 2];
        const lat = (bayPattern[rank % bayPattern.length] || 0) * 7.5;
        const lx = -Math.sin(t.heading), ly = Math.cos(t.heading);
        goal.x += lx * lat;
        goal.z -= ly * lat;
      }
    }
  }

  clampAboveGround(goal, 0.22);
  return { goal, heading: desiredHeading };
}

function moveToward(entity, f, isTruck = false) {
  const t = entity.target;
  if (!t) return;
  const o = entity.obj;
  const { goal, heading: desiredHeading } = visualGoalForEntity(entity, isTruck);
  const dist = o.position.distanceTo(goal);
  // Avoid jarring post-blast instant teleports across the pit wall; glide cleanly when returning from blast hold
  const returningFromBlast = Boolean(isTruck && o.userData.wasBlastHeld && S.blastEffects.length === 0);
  // Snap cleanly when changing state across ramp corners or large hops so LERP never cuts across other trucks
  const stateChanged = Boolean(isTruck && o.userData.lastState && o.userData.lastState !== t.state);
  o.userData.lastState = t.state;
  if ((!o.userData.placed || dist > 28 || (stateChanged && dist > 10)) && !returningFromBlast) {
    o.position.copy(goal);
    o.rotation.y = desiredHeading;
    o.userData.placed = true;
  } else {
    const stepF = returningFromBlast ? Math.min(0.28, f * 1.4) : f;
    o.position.lerp(goal, stepF);
    o.rotation.y = angleLerp(o.rotation.y, desiredHeading, stepF);
    if (returningFromBlast && dist < 3.0) o.userData.wasBlastHeld = false;
  }
  // Keep ground-riding entities flush with actual terrain height (prevents 5-7m mid-air floating during
  // pushback bench relocations, haulage turns, or blast-hold returns while preserving elevated ramp decks).
  const onElevatedRamp = Boolean(
    isTruck && (
      t.on_elevated_ramp || t.state === 'ramp_down' || t.state === 'ramp_up' || t.state === 'dump'
      || (t.state === 'queue' && t.in_pit)
      || ((t.state === 'haul' || t.state === 'return') && t.material !== 'topsoil'
          && findNearestDumpRamp(o.position.x, -o.position.z, 24.0))
    )
  );
  if (S.heights && (!isTruck || !onElevatedRamp)) {
    const pad = isTruck ? 0.22 : 0.18;
    o.position.y = (heightAt(o.position.x, -o.position.z) + pad) - S.zRef;
  } else {
    clampAboveGround(o.position, 0.2);
  }
}

// ---------------------------------------------------------------- HUD
let autoBlastPending = false;
let dewaterPending = false;
let ardTreatPending = false;
let zeroDischargePending = false;

// ------------------------------------------------ Phase 16a 3D Optimised Pit Shell Overlay
let lastOptShellKey = '';
function updateOptimalPitShellVisual(shell) {
  const key = shell && shell.ultimate ? JSON.stringify(shell.ultimate.rect) + ':' + shell.ultimate.depth_m : 'none';
  if (key === lastOptShellKey) return;
  lastOptShellKey = key;
  if (S.optShellGroup) {
    removeGroup(S.optShellGroup);
    S.optShellGroup = null;
  }
  if (!shell || !shell.ultimate || !S.heights) return;
  const g = new THREE.Group();
  const addShell = (sh, col, lblTxt, labelNorth) => {
    if (!sh || !sh.rect) return;
    const [x, y, w, l] = sh.rect;
    const d = Number(sh.depth_m || 20);
    const zTop = heightAt(x + w * 0.5, y + l * 0.5) + 0.6;
    const zBot = zTop - d;
    const boxGeo = new THREE.BoxGeometry(w, d, l);
    const edges = new THREE.EdgesGeometry(boxGeo);
    const line = new THREE.LineSegments(edges, new THREE.LineBasicMaterial({ color: col, transparent: true, opacity: 0.92 }));
    line.position.copy(toV(x + w * 0.5, y + l * 0.5, zBot + d * 0.5));
    g.add(line);
    const fill = new THREE.Mesh(boxGeo, new THREE.MeshBasicMaterial({ color: col, transparent: true, opacity: 0.08, depthWrite: false }));
    fill.position.copy(line.position);
    g.add(fill);
    const tag = label(lblTxt);
    const ly = labelNorth ? (y + l + 4.0) : (y - 4.0);
    tag.position.copy(toV(x + w * 0.5, ly, zTop + 2.5));
    g.add(tag);
  };
  addShell(shell.ultimate, 0xe879f9, `Ultimate Pit (${shell.ultimate.depth_m}m · $${(shell.ultimate.net_value_usd / 1e6).toFixed(1)}M)`, true);
  if (shell.starter) {
    addShell(shell.starter, 0x38bdf8, `Starter Shell (${shell.starter.depth_m}m)`, false);
  }
  scene.add(g);
  S.optShellGroup = g;
}

// ------------------------------------------------ 3D pit lake & map inspector
let lastPitLakeKey = '';
function updatePitLakeVisual(s) {
  const layout = S.lastLayout;
  const pits = layout?.pits || [];
  const depth = Number(s?.pit_water_depth_m ?? 0);
  const elev = s?.pit_water_elevation_m;
  const pit = pits[0];
  const dewaterOn = s?.dewatering_on !== false;
  const key = pit && depth > 0.05 && elev != null
    ? `${pit.id}:${pit.rect.join(',')}:${Number(elev).toFixed(2)}:${depth.toFixed(2)}:${dewaterOn ? 1 : 0}`
    : 'none';
  if (key === lastPitLakeKey) return;
  lastPitLakeKey = key;
  removeGroup(S.pitLakeGroup);
  S.pitLakeGroup = null;
  if (!pit || depth <= 0.05 || elev == null) return;
  const [x, y, w, l] = pit.rect;
  const inset = Math.min(w, l) * 0.14;
  const pw = Math.max(4, w - 2 * inset);
  const pl = Math.max(4, l - 2 * inset);
  const g = new THREE.Group();
  const lake = new THREE.Mesh(
    new THREE.PlaneGeometry(pw, pl),
    new THREE.MeshStandardMaterial({ color: 0x0284c7, map: TEX.water, roughness: 0.15, metalness: 0.14, transparent: true, opacity: 0.78, side: THREE.DoubleSide })
  );
  lake.rotation.x = -Math.PI / 2;
  lake.position.copy(toV(x + w / 2, y + l / 2, Number(elev)));
  g.add(lake);

  // V87: Floating Pit Dewatering Sump Pump Pontoon & Blue Rising Main Hose toward rim portal
  if (dewaterOn) {
    const px = x + w * 0.5, py = y + l * 0.5, pz = Number(elev);
    const pontoon = new THREE.Mesh(
      new THREE.BoxGeometry(4.6, 1.1, 3.2),
      new THREE.MeshStandardMaterial({ color: 0xf59e0b, roughness: 0.45, metalness: 0.35 })
    );
    pontoon.position.copy(toV(px, py, pz + 0.55));
    g.add(pontoon);
    const pumpHouse = new THREE.Mesh(
      new THREE.BoxGeometry(2.4, 1.4, 1.8),
      new THREE.MeshStandardMaterial({ color: 0x1e293b, roughness: 0.5, metalness: 0.5 })
    );
    pumpHouse.position.copy(toV(px, py, pz + 1.55));
    g.add(pumpHouse);
    const rimPt = Array.isArray(pit.loading_point) ? pit.loading_point : [x + w, y + l * 0.5];
    const rimZ = S.heights ? heightAt(rimPt[0], rimPt[1]) + 0.4 : pz + 10.0;
    const pStart = toV(px, py, pz + 1.4);
    const pEnd = toV(rimPt[0], rimPt[1], rimZ);
    const pipeVec = pEnd.clone().sub(pStart);
    const pipeLen = pipeVec.length();
    if (pipeLen > 1.0) {
      const pipeMesh = new THREE.Mesh(
        new THREE.CylinderGeometry(0.32, 0.32, pipeLen, 8),
        new THREE.MeshStandardMaterial({ color: 0x38bdf8, roughness: 0.35, metalness: 0.4 })
      );
      pipeMesh.position.copy(pStart.clone().add(pEnd).multiplyScalar(0.5));
      pipeMesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), pipeVec.normalize());
      g.add(pipeMesh);
    }
  }

  const tag = label(`Pit Lake (${depth.toFixed(1)} m · ${fmt(s.pit_water_m3 ?? 0)} m³)`, 'label label-facility');
  tag.position.copy(toV(x + w / 2, y + l / 2, Number(elev) + 2.5));
  g.add(tag);
  scene.add(g);
  S.pitLakeGroup = g;
}

function hitTestComponent(x, y) {
  const layout = S.lastLayout;
  if (!layout) return null;
  // V75: Live moving trucks & hydraulic excavators (within 8 m) take click priority so students can inspect live telemetry
  for (const [eid, ex] of S.excavators) {
    if (ex.target && Math.hypot(x - ex.target.x, y - ex.target.y) <= 8) {
      return { type: 'excavator', id: eid, item: ex.target };
    }
  }
  for (const [tid, tr] of S.trucks) {
    if (tr.target && Math.hypot(x - tr.target.x, y - tr.target.y) <= 7.5) {
      return { type: 'truck', id: tid, item: tr.target };
    }
  }
  // Point / small-footprint items first (pumps, drillholes)
  for (const pm of (layout.pumps || [])) {
    if (Math.hypot(x - pm.x, y - pm.y) <= 9) return { type: 'pump', id: pm.id, item: pm };
  }
  if (S.showDrillholes) {
    for (const dh of (layout.drillholes || [])) {
      if (Math.hypot(x - dh.x, y - dh.y) <= 7) return { type: 'drillhole', id: dh.id, item: dh };
    }
  }
  // Linear conveyance (within 6 m)
  for (const p of (layout.water_pipes || [])) {
    if (ptToPolylineDist(x, y, p.points) <= 6) return { type: 'water_pipe', id: p.id, item: p };
  }
  for (const ch of (layout.channels || [])) {
    if (ptToPolylineDist(x, y, ch.points) <= 6) return { type: 'channel', id: ch.id, item: ch };
  }
  for (const c of (layout.conveyors || [])) {
    if (ptToPolylineDist(x, y, c.points) <= 6) return { type: 'conveyor', id: c.id, item: c };
  }
  for (const pl of (layout.pipelines || [])) {
    if (ptToPolylineDist(x, y, pl.points) <= 6) return { type: 'pipeline', id: pl.id, item: pl };
  }
  // Rectangular facilities
  const inRect = (r) => r && x >= r[0] && x <= r[0] + r[2] && y >= r[1] && y <= r[1] + r[3];
  for (const wp of (layout.water_ponds || [])) {
    if (inRect(wp.rect)) return { type: 'water_pond', id: wp.id, item: wp };
  }
  for (const tsf of (layout.tsfs || [])) {
    if (inRect(tsf.rect)) return { type: 'tsf', id: tsf.id, item: tsf };
  }
  for (const pl of (layout.plants || [])) {
    if (inRect(pl.rect)) return { type: 'plant', id: pl.id, item: pl };
  }
  for (const d of (layout.dumps || [])) {
    if (inRect(d.rect)) return { type: 'dump', id: d.id, item: d };
  }
  for (const pit of (layout.pits || [])) {
    if (inRect(pit.rect)) return { type: 'pit', id: pit.id, item: pit };
  }
  // Haul roads last (so touching a dump/pit shows the facility)
  for (const r of (layout.road_items || [])) {
    if (ptToPolylineDist(x, y, r.points) <= 6) return { type: 'road', id: r.id, item: r };
  }
  return null;
}

function resolveHitItem(ref) {
  const layout = S.lastLayout;
  if (!ref) return null;
  if (ref.type === 'truck') {
    const tr = S.trucks.get(ref.id);
    return tr?.target ? { type: 'truck', id: ref.id, item: tr.target } : null;
  }
  if (ref.type === 'excavator') {
    const ex = S.excavators.get(ref.id);
    return ex?.target ? { type: 'excavator', id: ref.id, item: ex.target } : null;
  }
  if (!layout) return null;
  const map = {
    pit: layout.pits,
    dump: layout.dumps,
    plant: layout.plants,
    tsf: layout.tsfs,
    water_pond: layout.water_ponds,
    channel: layout.channels,
    water_pipe: layout.water_pipes,
    pump: layout.pumps,
    drillhole: layout.drillholes,
    road: layout.road_items || [],
    conveyor: layout.conveyors,
    pipeline: layout.pipelines,
  };
  const arr = map[ref.type] || [];
  const item = arr.find((o) => o.id === ref.id);
  return item ? { type: ref.type, id: ref.id, item } : null;
}

function describeComponent(hit) {
  const s = S.lastStats || {};
  const it = hit.item;
  const rows = [];
  let title = '';
  if (hit.type === 'truck') {
    title = `Haul Truck T${it.id}`;
    const qMin = (Number(it.queue_time_s || 0) / 60).toFixed(1);
    const dqMin = (Number(it.dump_queue_time_s || 0) / 60).toFixed(1);
    rows.push(['Activity', stateLabel(it.state || 'idle') + (it.yielded ? ' (yielding)' : '')]);
    rows.push(['Payload', `${fmt(it.payload_t ?? 0, 1)} t (${String(it.material || 'waste').toUpperCase()})`]);
    if (Number(it.payload_t || 0) > 0.1 && Number(it.grade_gt || 0) > 0) {
      rows.push(['Load Grade', `${Number(it.grade_gt).toFixed(2)} ${S.gradeUnit}`]);
    }
    rows.push(['Destination', String(it.dest_label || 'Active Dump')]);
    rows.push(['Loads Hauled', `${fmt(it.loads ?? 0)} loads`]);
    rows.push(['Queue Wait', `Pit ${qMin} min · Dump ${dqMin} min`]);
    if (it.fuel_l_h != null) {
      rows.push(['Fuel / CO₂e', `${Number(it.fuel_l_h).toFixed(1)} L/h · ${Number(it.co2_kg_h ?? 0).toFixed(0)} kg CO₂e/h`]);
    }
  } else if (hit.type === 'excavator') {
    title = `Excavator EX${it.id}`;
    rows.push(['Status', stateLabel(it.state || 'idle')]);
    rows.push(['Utilization', `${Number(it.util_pct ?? 0).toFixed(1)}% (${(Number(it.busy_s || 0) / 3600).toFixed(1)} h busy)`]);
    rows.push(['Bucket Payload', `${Number(it.bucket_t ?? 22.4).toFixed(1)} t / pass`]);
    rows.push(['Loading Truck', it.truck_id ? `Haul Truck T${it.truck_id}` : 'Waiting for truck']);
    rows.push(['Position', `x ${Number(it.x ?? 0).toFixed(0)} m, y ${Number(it.y ?? 0).toFixed(0)} m, z ${Number(it.z ?? 0).toFixed(1)} m`]);
  } else if (hit.type === 'pit') {
    title = `Pit ${it.id}`;
    const [x, y, w, l] = it.rect;
    const curBench = it.current_bench ?? s.pit_bench ?? 0;
    const nBenches = it.n_benches ?? s.pit_benches ?? 0;
    const remM3 = it.removed_bank_m3 ?? s.pit_removed_bank_m3 ?? 0;
    const prog = it.progress ?? s.pit_progress ?? 0;
    const blastM3 = it.blasted_in_place_m3 ?? s.blasted_in_place_m3 ?? 0;
    rows.push(['Footprint', `${w.toFixed(0)} × ${l.toFixed(0)} m (${fmt(w * l)} m²)`]);
    rows.push(['Bench / Depth', `Bench ${curBench}/${nBenches} · ${Number(it.depth ?? 0).toFixed(0)} m`]);
    rows.push(['Excavation', `${fmt(prog * 100, 1)}% (${fmt(remM3)} bank m³)`]);
    rows.push(['Slope / FoS', `${Number(it.overall_slope_deg ?? s.overall_slope_deg ?? 0).toFixed(1)}° · FoS ${Number(s.wall_fos ?? 2).toFixed(2)} (${String(s.stability_status ?? 'safe').toUpperCase()})`]);
    const pw = Number(s.pit_water_m3 ?? 0);
    const pwd = Number(s.pit_water_depth_m ?? 0);
    rows.push(['Pit Water', pw > 0.5 ? `${fmt(pw)} m³ (depth ${pwd.toFixed(1)} m)` : 'Dry (0 m³)']);
    rows.push(['Pre-strip', `Topsoil ${it.topsoil_stripped ? 'stripped' : 'pending'} · Free-dig ${fmt(s.free_dig_bank_m3 ?? 0)} m³`]);
    rows.push(['Blasted Rock', `${fmt(blastM3)} bank m³`]);
  } else if (hit.type === 'dump') {
    const labelMap = {
      topsoil: 'Topsoil Stockpile',
      ore: 'Ore Stockpile',
      waste: it.waste_class === 'paf' ? 'PAF Waste Dump' : 'NAF Waste Dump',
    };
    title = `${labelMap[it.kind] || 'Dump'} ${it.id}`;
    const [x, y, w, l] = it.rect;
    const dumpT = Number(it.tonnes ?? 0);
    const fillPct = Number(it.fill_pct ?? 0);
    rows.push(['Footprint', `${w.toFixed(0)} × ${l.toFixed(0)} m (lift ${Number(it.lift_height ?? 10).toFixed(0)} m · ${fmt(fillPct, 1)}% full)`]);
    if (it.kind === 'ore') {
      rows.push(['Stockpiled Ore', `${fmt(it.tonnes ?? s.ore_stockpile_t ?? 0)} t`]);
      const gAu = dumpT > 0.1 && it.grade_gt != null ? it.grade_gt : (s.ore_grade_gt ?? 0);
      const gCu = dumpT > 0.1 && it.cu_pct != null ? it.cu_pct : (s.ore_cu_pct ?? 0);
      const gFe = dumpT > 0.1 && it.fe_pct != null ? it.fe_pct : (s.ore_fe_pct ?? 0);
      rows.push(['Avg Grade', S.deposit === 'copper' ? `${fmt(gCu, 2)}% Cu` : (S.deposit === 'iron' ? `${fmt(gFe, 1)}% Fe` : `${fmt(gAu, 2)} g/t Au`)]);
      rows.push(['Milled to Date', `${fmt(s.ore_processed_t ?? 0)} t`]);
    } else if (it.kind === 'topsoil') {
      rows.push(['Topsoil Stored', `${fmt(it.tonnes ?? s.topsoil_stripped_t ?? 0)} t`]);
    } else if (it.waste_class === 'paf') {
      rows.push(['PAF Segregated', `${fmt(it.tonnes ?? s.paf_waste_segregated_t ?? 0)} t`]);
      rows.push(['ARD Protection', 'Engineered lined pad (90% lower ARD)']);
    } else {
      rows.push(['NAF Waste Dumped', `${fmt(it.tonnes ?? s.naf_waste_t ?? s.waste_dumped_t ?? 0)} t`]);
      const pafHere = Number(it.paf_t ?? 0);
      if (pafHere > 1) {
        rows.push(['Co-disposed PAF', `${fmt(pafHere)} t (ARD risk)`]);
      } else if ((s.paf_waste_unsegregated_t ?? 0) > 1 && it.tonnes == null) {
        rows.push(['Co-disposed PAF', `${fmt(s.paf_waste_unsegregated_t)} t (ARD risk)`]);
      }
    }
    if (Number(it.rehab_frac ?? 0) > 0.005) {
      rows.push(['Rehabilitated', `${fmt(Number(it.rehab_frac) * 100, 1)}% (${fmt(it.rehab_area_m2 ?? 0)} m²)`]);
    }
    const rainMm = Number(s.rainfall_mm_day ?? 0);
    const runoffM3d = (w * l) * (rainMm / 1000) * (it.kind === 'topsoil' ? 0.30 : 0.45);
    rows.push(['Est. Runoff', `${fmt(runoffM3d, 1)} m³/day @ ${rainMm} mm/d`]);
  } else if (hit.type === 'plant') {
    title = `${it.route_label || 'Processing Plant'} ${it.id}`;
    rows.push(['Status', String(it.state || s.plant_state || 'idle').replace(/_/g, ' ')]);
    const effRec = Number(it.eff_recovery_pct ?? (it.recovery ?? 0.9) * 100);
    rows.push(['Capacity', `${fmt(it.throughput_tpd ?? 0)} t/day · Rec ${fmt(effRec, 0)}%`]);
    if (it.rom_buffer_hours != null) {
      rows.push(['ROM Buffer', `${Number(it.rom_buffer_hours).toFixed(1)} h`]);
    }
    rows.push(['Ore Processed', `${fmt(it.ore_processed_t ?? s.ore_processed_t ?? 0)} t`]);
    const plFe = Number(it.fe_recovered_t ?? s.fe_recovered_t ?? 0);
    const plCu = Number(it.cu_recovered_t ?? s.cu_recovered_t ?? 0);
    const plAu = Number(it.gold_recovered_oz ?? s.gold_recovered_oz ?? 0);
    const metalStr = plFe > 0
      ? `${fmt(plFe, 1)} t Fe`
      : (plCu > 0 && plAu > 0
        ? `${fmt(plAu, 1)} oz Au · ${fmt(plCu, 1)} t Cu`
        : (plCu > 0
          ? `${fmt(plCu, 2)} t Cu`
          : `${fmt(plAu, 1)} oz Au`));
    rows.push(['Metal Poured', metalStr]);
    rows.push(['Site Revenue', `$${fmt(s.revenue_usd ?? 0)}`]);
  } else if (hit.type === 'tsf') {
    title = `TSF ${it.id}`;
    const [x, y, w, l] = it.rect;
    rows.push(['Footprint', `${w.toFixed(0)} × ${l.toFixed(0)} m · Dam ${Number(it.dam_height_m ?? 15).toFixed(0)} m`]);
    rows.push(['Tailings Solids', `${fmt(it.solids_t ?? s.tsf_solids_t ?? 0)} t`]);
    rows.push(['Supernatant Pond', `${fmt(it.pond_volume_m3 ?? it.pond_m3 ?? s.tsf_pond_m3 ?? 0)} m³`]);
    rows.push(['Freeboard', `${fmt(it.freeboard_m ?? s.tsf_freeboard_m ?? 0, 2)} m`]);
    if (it.raise_target_height_m != null && Number(it.raise_target_height_m) > Number(it.dam_height_m ?? 15) + 0.05) {
      rows.push(['Dam Raise', `Constructing ${Number(it.dam_height_m).toFixed(1)} → ${Number(it.raise_target_height_m).toFixed(1)} m`]);
    }
    if (it.target_freeboard_m != null) {
      rows.push(['Setpoint FB', `${Number(it.target_freeboard_m).toFixed(2)} m (${it.setpoint_status || 'active'})`]);
    }
    const evapMm = Number(s.evaporation_mm_day ?? 0);
    const rainMm = Number(s.rainfall_mm_day ?? 0);
    rows.push(['Climate Net', `Rain ${rainMm} / Evap ${evapMm} mm/d`]);
  } else if (hit.type === 'water_pond') {
    title = `${it.label || 'Water Pond'} ${it.id}`;
    const [x, y, w, l] = it.rect;
    rows.push(['Footprint', `${w.toFixed(0)} × ${l.toFixed(0)} m · Depth ${Number(it.depth_m ?? 4).toFixed(1)} m`]);
    const capM3 = Number(it.capacity_m3 ?? it.usable_capacity_m3 ?? 0);
    rows.push(['Stored Volume', `${fmt(it.volume_m3 ?? 0)} / ${fmt(capM3)} m³ (${fmt(it.fill_pct ?? 0, 1)}%)`]);
    rows.push(['Water Depth / FB', `${Number(it.water_depth_m ?? 0).toFixed(2)} m · Freeboard ${Number(it.freeboard_m ?? 0).toFixed(2)} m`]);
    const ovM3 = Number(it.overflow_m3 ?? 0);
    const ovRate = Number(it.last_overflow_m3_day ?? 0);
    if (ovM3 > 0.1 || ovRate > 0.1) {
      rows.push(['Overflow', `${fmt(ovM3, 0)} m³ total${ovRate > 0.5 ? ` (+${fmt(ovRate, 0)} m³/d active)` : ''}`]);
    }
    if (it.target_depth_m != null) {
      rows.push(['Setpoint Depth', `${Number(it.target_depth_m).toFixed(2)} m (${it.setpoint_status || 'active'})`]);
    }
    rows.push(['Role', it.kind === 'evap_pond' ? 'Enhanced evaporation (1.35× pan rate)' : (it.kind === 'sediment_pond' ? 'TSS settling & mill reclaim' : 'Contact water storage & mill reclaim')]);
  } else if (hit.type === 'channel') {
    title = `${it.kind === 'diversion' ? 'Diversion Channel' : 'Drainage Channel'} ${it.id}`;
    rows.push(['Length', `${fmt(it.length_m ?? 0)} m`]);
    rows.push(['Design Capacity', `${fmt(it.capacity_m3_day ?? 15000)} m³/day`]);
    rows.push(['Role', it.kind === 'diversion' ? 'Intercepts upgradient clean runoff (−50% pad runoff)' : 'Gravity contact-water conveyance to ponds']);
  } else if (hit.type === 'water_pipe') {
    title = `Water Pipe ${it.id}`;
    rows.push(['Length', `${fmt(it.length_m ?? 0)} m · Ø${it.diameter_mm ?? 300} mm HDPE`]);
    rows.push(['Capacity', `${fmt(it.capacity_m3_day ?? 3000)} m³/day`]);
    rows.push(['Route', `${it.source || it.from_node || 'source'} → ${it.dest || it.to_node || 'destination'}`]);
    if (Number(it.last_flow_m3_day ?? 0) > 0.1) {
      rows.push(['Live Flow', `${fmt(it.last_flow_m3_day, 1)} m³/day`]);
    }
    rows.push(['Site Pumped', `${fmt(s.pump_transfer_m3 ?? 0)} m³`]);
  } else if (hit.type === 'pump') {
    title = `Pump Station ${it.id}`;
    rows.push(['Location', `x ${Number(it.x).toFixed(0)} m, y ${Number(it.y).toFixed(0)} m`]);
    if (it.node) rows.push(['Attached Node', String(it.node)]);
    rows.push(['Capacity', `${fmt(it.capacity_m3_day ?? 3000)} m³/day`]);
    if (Number(it.last_flow_m3_day ?? 0) > 0.1) {
      rows.push(['Live Flow', `${fmt(it.last_flow_m3_day, 1)} m³/day`]);
    }
    rows.push(['Role', 'Boosts pit dewatering & water pipe transfers']);
  } else if (hit.type === 'drillhole') {
    title = `Drillhole DH${it.id}`;
    const unit = it.unit || S.gradeUnit || 'g/t';
    rows.push(['Collar', `x ${Number(it.x).toFixed(0)} m, y ${Number(it.y).toFixed(0)} m (z ${Number(it.collar_z ?? 0).toFixed(1)} m)`]);
    rows.push(['Depth', `${Number(it.depth_m ?? 50).toFixed(0)} m (${(it.intervals || []).length} assays)`]);
    rows.push(['Peak Grade', `${Number(it.max_grade_gt ?? 0).toFixed(2)} ${unit}`]);
    rows.push(['Avg Grade', `${Number(it.avg_grade_gt ?? 0).toFixed(2)} ${unit}`]);
    rows.push(['Ore Intercepts', `${Number(it.ore_metres ?? 0).toFixed(0)} m ≥ cutoff`]);
  } else if (hit.type === 'road') {
    title = `Haul Road ${it.id}`;
    rows.push(['Length', `${fmt(it.length_m ?? 0)} m · Width ${Number(it.width ?? 14).toFixed(0)} m`]);
    rows.push(['Active Fleet', `${s.trucks ?? 0} trucks`]);
  } else if (hit.type === 'conveyor') {
    title = `Ore Conveyor ${it.id}`;
    const stText = String(it.state || (S.plantRunning ? 'running' : 'standby')).replace(/_/g, ' ');
    const rateTph = Number(it.rate_tph ?? 0);
    const rateTpd = Number(it.rate_tpd ?? 0);
    const capTph = Number(it.capacity_tph ?? 0);
    const util = Number(it.utilization_pct ?? 0);
    const conveyed = Number(it.ore_conveyed_t ?? s.ore_processed_t ?? 0);
    const bufH = Number(it.buffer_hours ?? 0);
    rows.push(['Route', `Ore Stockpile ${it.stockpile_id ?? '?'} → Plant ${it.plant_id ?? '?'}`]);
    rows.push(['Length', `${fmt(it.length_m ?? 0)} m`]);
    rows.push(['Status', stText]);
    rows.push(['Live Rate', `${fmt(rateTph, 1)} t/h (${fmt(rateTpd)} t/d)`]);
    rows.push(['Capacity / Util', `${fmt(capTph, 1)} t/h · ${fmt(util, 1)}% util`]);
    rows.push(['Total Conveyed', `${fmt(conveyed)} t`]);
    rows.push(['Feed Buffer', `${fmt(it.stockpile_t ?? 0)} t (${bufH >= 24 ? `${(bufH / 24).toFixed(1)} d` : `${bufH.toFixed(1)} h`})`]);
    rows.push(['Belt / Drive', `${Number(it.belt_speed_m_s ?? 0).toFixed(1)} m/s · ${fmt(it.power_kw ?? 0, 1)} kW`]);
  } else if (hit.type === 'pipeline') {
    title = `Slurry & Reclaim Pipeline ${it.id}`;
    rows.push(['Length', `${fmt(it.length_m ?? 0)} m`]);
    rows.push(['Reclaim Water', `${fmt(s.reclaim_water_m3 ?? 0)} m³`]);
  }
  return { title, rows };
}

function computeConnectedNetwork(hit) {
  const layout = S.lastLayout;
  const upNames = [], downNames = [];
  const upRects = [], downRects = [], upLines = [], downLines = [];
  if (!layout || !hit) return { upNames, downNames, upRects, downRects, upLines, downLines };

  const nodeKey = hit.type === 'water_pond' ? `pond:${hit.id}` : `${hit.type}:${hit.id}`;
  const addNodeRect = (key, targetRects, targetNames) => {
    if (!key) return;
    const [k, sid] = String(key).split(':');
    const nid = Number(sid);
    if (k === 'pit') {
      const p = (layout.pits || []).find((x) => x.id === nid);
      if (p) { targetRects.push(p.rect); targetNames.push(`Pit ${nid}`); }
    } else if (k === 'pond') {
      const wp = (layout.water_ponds || []).find((x) => x.id === nid);
      if (wp) { targetRects.push(wp.rect); targetNames.push(`${wp.label || 'Pond'} ${nid}`); }
    } else if (k === 'tsf') {
      const t = (layout.tsfs || []).find((x) => x.id === nid);
      if (t) { targetRects.push(t.rect); targetNames.push(`TSF ${nid}`); }
    } else if (k === 'dump') {
      const d = (layout.dumps || []).find((x) => x.id === nid);
      if (d) { targetRects.push(d.rect); targetNames.push(`Pad ${nid}`); }
    } else if (k === 'plant') {
      const pl = (layout.plants || []).find((x) => x.id === nid);
      if (pl) { targetRects.push(pl.rect); targetNames.push(`Plant ${nid}`); }
    }
  };

  if (hit.type === 'truck') {
    title = `Haul Truck T${it.id}`;
    const qMin = (Number(it.queue_time_s || 0) / 60).toFixed(1);
    const dqMin = (Number(it.dump_queue_time_s || 0) / 60).toFixed(1);
    rows.push(['Activity', stateLabel(it.state || 'idle') + (it.yielded ? ' (yielding)' : '')]);
    rows.push(['Payload', `${fmt(it.payload_t ?? 0, 1)} t (${String(it.material || 'waste').toUpperCase()})`]);
    if (Number(it.payload_t || 0) > 0.1 && Number(it.grade_gt || 0) > 0) {
      rows.push(['Load Grade', `${Number(it.grade_gt).toFixed(2)} ${S.gradeUnit}`]);
    }
    rows.push(['Destination', String(it.dest_label || 'Active Dump')]);
    rows.push(['Loads Hauled', `${fmt(it.loads ?? 0)} loads`]);
    rows.push(['Queue Wait', `Pit ${qMin} min · Dump ${dqMin} min`]);
    if (it.fuel_l_h != null) {
      rows.push(['Fuel / CO₂e', `${Number(it.fuel_l_h).toFixed(1)} L/h · ${Number(it.co2_kg_h ?? 0).toFixed(0)} kg CO₂e/h`]);
    }
  } else if (hit.type === 'excavator') {
    title = `Excavator EX${it.id}`;
    rows.push(['Status', stateLabel(it.state || 'idle')]);
    rows.push(['Utilization', `${Number(it.util_pct ?? 0).toFixed(1)}% (${(Number(it.busy_s || 0) / 3600).toFixed(1)} h busy)`]);
    rows.push(['Bucket Payload', `${Number(it.bucket_t ?? 22.4).toFixed(1)} t / pass`]);
    rows.push(['Loading Truck', it.truck_id ? `Haul Truck T${it.truck_id}` : 'Waiting for truck']);
    rows.push(['Position', `x ${Number(it.x ?? 0).toFixed(0)} m, y ${Number(it.y ?? 0).toFixed(0)} m, z ${Number(it.z ?? 0).toFixed(1)} m`]);
  } else if (hit.type === 'pit') {
    for (const r of (layout.roads || [])) downLines.push(r.points);
    for (const d of (layout.dumps || [])) {
      if (d.tip_point) {
        downRects.push(d.rect);
        downNames.push(d.kind === 'ore' ? `Ore SP ${d.id}` : (d.kind === 'topsoil' ? `Topsoil ${d.id}` : (d.waste_class === 'paf' ? `PAF ${d.id}` : `Waste ${d.id}`)));
      }
    }
  } else if (hit.type === 'dump') {
    for (const p of (layout.pits || [])) { upRects.push(p.rect); upNames.push(`Pit ${p.id}`); }
    for (const r of (layout.roads || [])) upLines.push(r.points);
    if (hit.item.kind === 'ore') {
      for (const cv of (layout.conveyors || [])) {
        if (cv.stockpile_id === hit.id) {
          downLines.push(cv.points);
          addNodeRect(`plant:${cv.plant_id}`, downRects, downNames);
        }
      }
    }
  } else if (hit.type === 'plant') {
    for (const cv of (layout.conveyors || [])) {
      if (cv.plant_id === hit.id) {
        upLines.push(cv.points);
        addNodeRect(`dump:${cv.stockpile_id}`, upRects, upNames);
      }
    }
    for (const pp of (layout.pipelines || [])) {
      if (pp.plant_id === hit.id) {
        downLines.push(pp.points);
        addNodeRect(`tsf:${pp.tsf_id}`, downRects, downNames);
      }
    }
  } else if (hit.type === 'tsf') {
    for (const pp of (layout.pipelines || [])) {
      if (pp.tsf_id === hit.id) {
        upLines.push(pp.points);
        addNodeRect(`plant:${pp.plant_id}`, upRects, upNames);
      }
    }
  }

  // Water pipes & channels apply to Pit, Pond, TSF, Dump, Plant, Pump
  for (const wp of (layout.water_pipes || [])) {
    if (wp.from_node === nodeKey || wp.source === nodeKey) {
      downLines.push(wp.points);
      addNodeRect(wp.to_node || wp.dest, downRects, downNames);
    } else if (wp.to_node === nodeKey || wp.dest === nodeKey) {
      upLines.push(wp.points);
      addNodeRect(wp.from_node || wp.source, upRects, upNames);
    }
  }
  for (const ch of (layout.channels || [])) {
    if (ch.source === nodeKey) {
      downLines.push(ch.points);
      addNodeRect(ch.dest, downRects, downNames);
    } else if (ch.dest === nodeKey) {
      upLines.push(ch.points);
      addNodeRect(ch.source, upRects, upNames);
    }
  }
  if (hit.type === 'pump') {
    const pNode = hit.item.node;
    if (pNode) addNodeRect(pNode, upRects, upNames);
    for (const wp of (layout.water_pipes || [])) {
      if (wp.id === hit.item.pipe_id || wp.source === pNode || wp.from_node === pNode) {
        downLines.push(wp.points);
        addNodeRect(wp.to_node || wp.dest, downRects, downNames);
      }
    }
  }

  return {
    upNames: [...new Set(upNames)],
    downNames: [...new Set(downNames)],
    upRects, downRects, upLines, downLines,
  };
}

let lastNetworkHighlightKey = '';

function updateNetworkHighlight(hit, pinned) {
  const key = (hit && pinned && S.heights)
    ? `${hit.type}:${hit.id}:${S.lastLayoutVersion ?? 0}:${JSON.stringify(hit.item?.rect || [])}`
    : '';
  if (key === lastNetworkHighlightKey) return;
  lastNetworkHighlightKey = key;

  if (S.networkHighlightGroup) {
    removeGroup(S.networkHighlightGroup);
    S.networkHighlightGroup = null;
  }
  if (!key) return;
  const net = computeConnectedNetwork(hit);
  const grp = new THREE.Group();
  const addRectHalo = (rect, colorHex, elevPad = 1.5) => {
    if (!rect || rect.length < 4) return;
    const [x, y, w, l] = rect;
    // Sample max elevation around the 8 perimeter points so pit halos ride high on the pit RIM (never buried!)
    const rimSamples = [
      heightAt(x, y), heightAt(x + w, y), heightAt(x, y + l), heightAt(x + w, y + l),
      heightAt(x + w * 0.5, y), heightAt(x + w * 0.5, y + l),
      heightAt(x, y + l * 0.5), heightAt(x + w, y + l * 0.5),
    ];
    const z = Math.max(...rimSamples) + elevPad;
    const mat = new THREE.MeshBasicMaterial({ color: colorHex, transparent: true, opacity: 0.92 });
    const t = 1.35;
    const s1 = new THREE.Mesh(new THREE.BoxGeometry(w + t, 0.7, t), mat);
    s1.position.copy(toV(x + w / 2, y, z)); grp.add(s1);
    const s2 = new THREE.Mesh(new THREE.BoxGeometry(w + t, 0.7, t), mat);
    s2.position.copy(toV(x + w / 2, y + l, z)); grp.add(s2);
    const s3 = new THREE.Mesh(new THREE.BoxGeometry(t, 0.7, l), mat);
    s3.position.copy(toV(x, y + l / 2, z)); grp.add(s3);
    const s4 = new THREE.Mesh(new THREE.BoxGeometry(t, 0.7, l), mat);
    s4.position.copy(toV(x + w, y + l / 2, z)); grp.add(s4);
    // Corner beacons so selected/connected facilities pop crisply in both dark and light themes
    for (const [cx, cy] of [[x, y], [x + w, y], [x, y + l], [x + w, y + l]]) {
      const post = new THREE.Mesh(new THREE.BoxGeometry(1.6, 3.2, 1.6), mat);
      post.position.copy(toV(cx, cy, z + 1.2));
      grp.add(post);
    }
  };
  const addLineGlow = (pts, colorHex) => {
    if (!pts || pts.length < 2) return;
    const mat = new THREE.MeshBasicMaterial({ color: colorHex, transparent: true, opacity: 0.85 });
    for (let i = 0; i < pts.length - 1; i++) {
      const [x1, y1] = pts[i], [x2, y2] = pts[i + 1];
      const horiz = Math.hypot(x2 - x1, y2 - y1);
      const nSub = Math.max(1, Math.min(16, Math.ceil(horiz / 8.0)));
      for (let s = 0; s < nSub; s++) {
        const f1 = s / nSub, f2 = (s + 1) / nSub;
        const ax = x1 + f1 * (x2 - x1), ay = y1 + f1 * (y2 - y1);
        const bx = x1 + f2 * (x2 - x1), by = y1 + f2 * (y2 - y1);
        const p1 = toV(ax, ay, heightAt(ax, ay) + 2.2);
        const p2 = toV(bx, by, heightAt(bx, by) + 2.2);
        const seg = p2.clone().sub(p1);
        const len = seg.length();
        if (len < 0.3) continue;
        const mid = p1.clone().add(p2).multiplyScalar(0.5);
        const cyl = new THREE.Mesh(new THREE.CylinderGeometry(0.62, 0.62, len + 0.2, 8), mat);
        cyl.position.copy(mid);
        cyl.quaternion.setFromUnitVectors(new THREE.Vector3(0, 1, 0), seg.normalize());
        grp.add(cyl);
      }
    }
  };
  if (hit.item?.rect) addRectHalo(hit.item.rect, 0xfef08a, 1.8);
  for (const r of net.upRects) addRectHalo(r, 0xf59e0b, 1.4);
  for (const r of net.downRects) addRectHalo(r, 0x38bdf8, 1.4);
  for (const l of net.upLines) addLineGlow(l, 0xf59e0b);
  for (const l of net.downLines) addLineGlow(l, 0x38bdf8);
  scene.add(grp);
  S.networkHighlightGroup = grp;
}

let lastInspActionKey = '';

async function fetchDeltaPreview(elId, args) {
  const el = $(elId);
  if (!el) return;
  try {
    const r = await post('/api/tool', { name: 'preview_modification', args });
    const summary = r?.result?.summary || r?.summary || r?.reply;
    if (r && r.ok !== false && summary) {
      el.classList.remove('err');
      el.textContent = `Preview: ${summary}`;
    } else {
      el.classList.add('err');
      el.textContent = r?.reply || r?.result?.message || r?.message || 'Blocked by overlap or map boundary';
    }
  } catch (e) {
    el.classList.add('err');
    el.textContent = e.message;
  }
}

function renderInspectorActions(hit, pinned) {
  const box = $('insp-actions');
  if (!box) return;
  if (!hit || !pinned) {
    box.hidden = true;
    box.innerHTML = '';
    lastInspActionKey = '';
    return;
  }
  const key = `${hit.type}:${hit.id}`;
  const unapprovedBpTask = (S.lastBlueprint?.tasks || []).find(
    (t) => t.facility_ref === key && !t.approved && t.status === 'planned'
  );
  const effectiveKey = unapprovedBpTask ? `${key}:planned:${unapprovedBpTask.id}` : key;
  if (effectiveKey === lastInspActionKey && box.contains(document.activeElement)) return;
  if (effectiveKey === lastInspActionKey && !box.hidden) return;
  lastInspActionKey = effectiveKey;

  if (unapprovedBpTask) {
    box.replaceChildren();
    const title = document.createElement('div');
    title.className = 'insp-edit-title';
    title.textContent = 'Planned in 2D Blueprint (Unapproved)';
    const info = document.createElement('div');
    info.className = 'insp-delta-preview';
    const hrs = (Number(unapprovedBpTask.duration_s || 0) / 3600).toFixed(0);
    info.textContent = `${unapprovedBpTask.stage_name || `Stage ${unapprovedBpTask.stage}`} · ${hrs} h (${unapprovedBpTask.equipment_label || 'Civil Crew'}) · Est. CAPEX $${fmt(unapprovedBpTask.capex_usd || 0)} — $0 spent until approved.`;
    const rmBtn = document.createElement('button');
    rmBtn.id = 'btn-insp-remove-bp';
    rmBtn.type = 'button';
    rmBtn.className = 'insp-edit-btn';
    rmBtn.textContent = 'Remove from Blueprint';
    rmBtn.addEventListener('click', async () => {
      rmBtn.disabled = true;
      await callTool('remove_blueprint_task', { facility_ref: key });
      S.pinnedHit = null;
      lastInspActionKey = '';
      if ($('inspector')) $('inspector').hidden = true;
    });
    box.append(title, info, rmBtn);
    box.hidden = false;
    return;
  }

  const it = hit.item;
  if (hit.type === 'truck') {
    title = `Haul Truck T${it.id}`;
    const qMin = (Number(it.queue_time_s || 0) / 60).toFixed(1);
    const dqMin = (Number(it.dump_queue_time_s || 0) / 60).toFixed(1);
    rows.push(['Activity', stateLabel(it.state || 'idle') + (it.yielded ? ' (yielding)' : '')]);
    rows.push(['Payload', `${fmt(it.payload_t ?? 0, 1)} t (${String(it.material || 'waste').toUpperCase()})`]);
    if (Number(it.payload_t || 0) > 0.1 && Number(it.grade_gt || 0) > 0) {
      rows.push(['Load Grade', `${Number(it.grade_gt).toFixed(2)} ${S.gradeUnit}`]);
    }
    rows.push(['Destination', String(it.dest_label || 'Active Dump')]);
    rows.push(['Loads Hauled', `${fmt(it.loads ?? 0)} loads`]);
    rows.push(['Queue Wait', `Pit ${qMin} min · Dump ${dqMin} min`]);
    if (it.fuel_l_h != null) {
      rows.push(['Fuel / CO₂e', `${Number(it.fuel_l_h).toFixed(1)} L/h · ${Number(it.co2_kg_h ?? 0).toFixed(0)} kg CO₂e/h`]);
    }
  } else if (hit.type === 'excavator') {
    title = `Excavator EX${it.id}`;
    rows.push(['Status', stateLabel(it.state || 'idle')]);
    rows.push(['Utilization', `${Number(it.util_pct ?? 0).toFixed(1)}% (${(Number(it.busy_s || 0) / 3600).toFixed(1)} h busy)`]);
    rows.push(['Bucket Payload', `${Number(it.bucket_t ?? 22.4).toFixed(1)} t / pass`]);
    rows.push(['Loading Truck', it.truck_id ? `Haul Truck T${it.truck_id}` : 'Waiting for truck']);
    rows.push(['Position', `x ${Number(it.x ?? 0).toFixed(0)} m, y ${Number(it.y ?? 0).toFixed(0)} m, z ${Number(it.z ?? 0).toFixed(1)} m`]);
  } else if (hit.type === 'pit') {
    const dep = Math.round(Number(it.depth ?? 25));
    const bat = Math.round(Number(it.batter_angle_deg ?? 70));
    const brm = Number(it.berm_width_m ?? 4);
    box.innerHTML = `
      <div class="insp-edit-title">Modify Pit Design (Simulated Excavation)</div>
      <div class="insp-edit-grid">
        <label>Depth (m)<input id="ed-pit-depth" type="number" min="5" max="100" step="5" value="${dep}"></label>
        <label>Batter (°)<input id="ed-pit-batter" type="number" min="35" max="85" step="2" value="${bat}"></label>
        <label>Berm (m)<input id="ed-pit-berm" type="number" min="0" max="15" step="1" value="${brm}"></label>
      </div>
      <div id="ed-pit-preview" class="insp-delta-preview">Computing live delta preview…</div>
      <button id="btn-ed-pit-apply" type="button" class="insp-edit-btn">Apply Pit Redesign</button>
      <div class="insp-edit-sep"></div>
      <div class="insp-edit-title">Phase 2 Lateral Pit Pushback</div>
      <div class="insp-edit-row">
        <label>Side
          <select id="ed-pb-dir">
            <option value="north">North</option>
            <option value="south">South</option>
            <option value="west">West</option>
            <option value="east">East</option>
          </select>
        </label>
        <label>Width (m)<input id="ed-pb-m" type="number" min="5" max="60" step="5" value="20"></label>
        <button id="btn-ed-pit-pushback" type="button" class="insp-edit-btn">Pushback</button>
      </div>
      <div id="ed-pb-preview" class="insp-delta-preview">Computing pushback delta…</div>
    `;
    box.hidden = false;
    const refreshPitPrev = () => fetchDeltaPreview('ed-pit-preview', {
      kind: 'pit_redesign', target_id: hit.id,
      depth_m: Number($('ed-pit-depth')?.value),
      batter_angle_deg: Number($('ed-pit-batter')?.value),
      berm_width_m: Number($('ed-pit-berm')?.value),
    });
    const refreshPbPrev = () => fetchDeltaPreview('ed-pb-preview', {
      kind: 'pit_pushback', target_id: hit.id,
      direction: $('ed-pb-dir')?.value || 'north',
      expand_m: Number($('ed-pb-m')?.value || 20),
    });
    for (const id of ['ed-pit-depth', 'ed-pit-batter', 'ed-pit-berm']) {
      $(id)?.addEventListener('input', refreshPitPrev);
    }
    for (const id of ['ed-pb-dir', 'ed-pb-m']) {
      $(id)?.addEventListener('change', refreshPbPrev);
      $(id)?.addEventListener('input', refreshPbPrev);
    }
    refreshPitPrev();
    refreshPbPrev();
    $('btn-ed-pit-apply')?.addEventListener('click', async () => {
      await callTool('draft_blueprint_expansion', {
        kind: 'pit_redesign',
        target_id: hit.id,
        depth_m: Number($('ed-pit-depth').value),
        batter_angle_deg: Number($('ed-pit-batter').value),
        berm_width_m: Number($('ed-pit-berm').value),
        approve_now: false,
      });
      lastInspActionKey = '';
    });
    $('btn-ed-pit-pushback')?.addEventListener('click', async () => {
      await callTool('draft_blueprint_expansion', {
        kind: 'pit_pushback',
        target_id: hit.id,
        direction: $('ed-pb-dir').value,
        expand_m: Number($('ed-pb-m').value),
        approve_now: false,
      });
      lastInspActionKey = '';
    });
  } else if (hit.type === 'dump') {
    const lifts = Number(it.max_lifts ?? 3);
    const rehabBtn = it.kind === 'waste' && Number(it.rehab_frac || 0) < 0.99
      ? `<button id="btn-ed-dump-rehab" type="button" class="insp-edit-btn secondary" title="Re-spread salvaged organic topsoil onto this pad to revegetate and reduce closure bond">Rehabilitate Pad</button>`
      : '';
    const liftRow = it.kind !== 'topsoil'
      ? `<div class="insp-edit-title">Expand Pad Storage (Current: ${lifts} lifts${Number(it.rehab_frac || 0) > 0 ? ` · Rehab ${Math.round(Number(it.rehab_frac) * 100)}%` : ''})</div>
         <div class="insp-edit-row"><button id="btn-ed-dump-lift" type="button" class="insp-edit-btn">+1 Lift ($120k)</button>${rehabBtn}</div>
         <div class="insp-edit-sep"></div>`
      : '';
    box.innerHTML = `
      ${liftRow}
      <div class="insp-edit-title">Extend Pad Footprint (Simulated Fill)</div>
      <div class="insp-edit-row">
        <label>Side
          <select id="ed-ext-dir">
            <option value="east">East</option>
            <option value="north">North</option>
            <option value="south">South</option>
            <option value="west">West</option>
          </select>
        </label>
        <label>Width (m)<input id="ed-ext-m" type="number" min="5" max="60" step="5" value="20"></label>
        <button id="btn-ed-dump-ext" type="button" class="insp-edit-btn">Extend</button>
      </div>
      <div id="ed-ext-preview" class="insp-delta-preview">Computing footprint extension delta…</div>
    `;
    box.hidden = false;
    const refreshExtPrev = () => fetchDeltaPreview('ed-ext-preview', {
      kind: 'dump_footprint', target_id: hit.id,
      direction: $('ed-ext-dir')?.value || 'east',
      expand_m: Number($('ed-ext-m')?.value || 20),
    });
    for (const id of ['ed-ext-dir', 'ed-ext-m']) {
      $(id)?.addEventListener('change', refreshExtPrev);
      $(id)?.addEventListener('input', refreshExtPrev);
    }
    refreshExtPrev();
    $('btn-ed-dump-lift')?.addEventListener('click', async () => {
      await callTool('draft_blueprint_expansion', {
        kind: 'dump_lift',
        target_id: hit.id,
        extra_lifts: 1,
        approve_now: false,
      });
      lastInspActionKey = '';
    });
    $('btn-ed-dump-rehab')?.addEventListener('click', async () => {
      await callTool('rehabilitate_dump', { dump_id: hit.id, fraction: 1.0 });
      lastInspActionKey = '';
    });
    $('btn-ed-dump-ext')?.addEventListener('click', async () => {
      await callTool('draft_blueprint_expansion', {
        kind: 'dump_footprint',
        target_id: hit.id,
        direction: $('ed-ext-dir').value,
        expand_m: Number($('ed-ext-m').value),
        approve_now: false,
      });
      lastInspActionKey = '';
    });
  } else if (hit.type === 'tsf') {
    const curFb = Number(it.target_freeboard_m ?? Math.max(2.0, Number(it.freeboard_m ?? 4.0))).toFixed(1);
    box.innerHTML = `
      <div class="insp-edit-title">TSF Dam Raise &amp; Freeboard Setpoint</div>
      <div id="ed-tsf-preview" class="insp-delta-preview">Computing staged raise delta…</div>
      <div class="insp-edit-row">
        <button id="btn-ed-tsf-raise" type="button" class="insp-edit-btn">Stage +3 m Dam Raise</button>
      </div>
      <div class="insp-edit-row">
        <label>Target Freeboard (m)<input id="ed-tsf-fb" type="number" min="1" max="35" step="0.5" value="${curFb}"></label>
        <button id="btn-ed-tsf-sp" type="button" class="insp-edit-btn">Set</button>
        <button id="btn-ed-tsf-clr" type="button" class="insp-edit-btn secondary">Clear</button>
      </div>
    `;
    box.hidden = false;
    fetchDeltaPreview('ed-tsf-preview', { kind: 'tsf_raise', target_id: hit.id, raise_m: 3.0 });
    $('btn-ed-tsf-raise')?.addEventListener('click', async () => {
      await callTool('draft_blueprint_expansion', {
        kind: 'tsf_raise',
        target_id: hit.id,
        raise_m: 3.0,
        approve_now: false,
      });
      lastInspActionKey = '';
    });
    $('btn-ed-tsf-sp')?.addEventListener('click', async () => {
      await callTool('set_water_setpoint', { target_type: 'tsf', target_id: hit.id, target_freeboard_m: Number($('ed-tsf-fb').value) });
      lastInspActionKey = '';
    });
    $('btn-ed-tsf-clr')?.addEventListener('click', async () => {
      await callTool('set_water_setpoint', { target_type: 'tsf', target_id: hit.id, clear: true });
      lastInspActionKey = '';
    });
  } else if (hit.type === 'water_pond') {
    const curTd = Number(it.target_depth_m ?? Math.max(0.5, Number(it.water_depth_m ?? 1.0) - 0.5)).toFixed(1);
    box.innerHTML = `
      <div class="insp-edit-title">Active Pond Drawdown Setpoint (Simulated Pumping)</div>
      <div class="insp-edit-row">
        <label>Target Depth (m)<input id="ed-pond-td" type="number" min="0" max="20" step="0.2" value="${curTd}"></label>
        <button id="btn-ed-pond-sp" type="button" class="insp-edit-btn">Set</button>
        <button id="btn-ed-pond-clr" type="button" class="insp-edit-btn secondary">Clear</button>
      </div>
    `;
    box.hidden = false;
    $('btn-ed-pond-sp')?.addEventListener('click', async () => {
      await callTool('set_water_setpoint', { target_type: 'pond', target_id: hit.id, target_depth_m: Number($('ed-pond-td').value) });
      lastInspActionKey = '';
    });
    $('btn-ed-pond-clr')?.addEventListener('click', async () => {
      await callTool('set_water_setpoint', { target_type: 'pond', target_id: hit.id, clear: true });
      lastInspActionKey = '';
    });
  } else if (hit.type === 'plant') {
    const tpd = Math.round(Number(it.throughput_tpd ?? 4000));
    box.innerHTML = `
      <div class="insp-edit-title">Plant Throughput &amp; Blueprint Mill Expansion</div>
      <div id="ed-pl-preview" class="insp-delta-preview">Computing mill expansion delta…</div>
      <div class="insp-edit-row">
        <label>Rate (t/day)<input id="ed-pl-tpd" type="number" min="200" max="50000" step="500" value="${tpd}"></label>
        <button id="btn-ed-pl-rate" type="button" class="insp-edit-btn">Set</button>
        <button id="btn-ed-pl-exp" type="button" class="insp-edit-btn">Stage +2k t/d</button>
      </div>
    `;
    box.hidden = false;
    fetchDeltaPreview('ed-pl-preview', { kind: 'plant_expansion', target_id: hit.id, add_tpd: 2000 });
    $('btn-ed-pl-rate')?.addEventListener('click', async () => {
      await callTool('set_plant_rate', { plant_id: hit.id, throughput_tpd: Number($('ed-pl-tpd').value) });
      lastInspActionKey = '';
    });
    $('btn-ed-pl-exp')?.addEventListener('click', async () => {
      await callTool('draft_blueprint_expansion', {
        kind: 'plant_expansion',
        target_id: hit.id,
        add_tpd: 2000,
        approve_now: false,
      });
      lastInspActionKey = '';
    });
  } else if (hit.type === 'pump') {
    const cap = Math.round(Number(it.capacity_m3_day ?? 3000));
    const isOn = it.active !== false;
    box.innerHTML = `
      <div class="insp-edit-title">Pump Station Control (${isOn ? 'RUNNING' : 'OFF'})</div>
      <div class="insp-edit-row">
        <label>Flow (m³/day)<input id="ed-pm-cap" type="number" min="100" max="50000" step="500" value="${cap}"></label>
        <button id="btn-ed-pm-apply" type="button" class="insp-edit-btn">Set</button>
        <button id="btn-ed-pm-tog" type="button" class="insp-edit-btn secondary">${isOn ? 'Turn OFF' : 'Turn ON'}</button>
      </div>
    `;
    box.hidden = false;
    $('btn-ed-pm-apply')?.addEventListener('click', async () => {
      await callTool('toggle_pump', { pump_id: hit.id, capacity_m3_day: Number($('ed-pm-cap').value) });
      lastInspActionKey = '';
    });
    $('btn-ed-pm-tog')?.addEventListener('click', async () => {
      await callTool('toggle_pump', { pump_id: hit.id, active: !isOn });
      lastInspActionKey = '';
    });
  } else if (hit.type === 'road') {
    const pts = Array.isArray(it.points) ? it.points : [];
    const curLen = Number(it.length_m || 0);
    const maxG = Number(S.lastStats?.max_route_grade_pct || 0);
    box.innerHTML = `
      <div class="insp-edit-title">Reroute Haul Road ${hit.id} (Stage 5 Blueprint)</div>
      <div class="insp-delta-preview">Current length ${curLen.toFixed(0)} m · Max site grade ${maxG.toFixed(1)}% · Pick 2+ new waypoints to stage a non-disruptive reroute.</div>
      <div class="insp-edit-row">
        <button id="btn-ed-road-reroute" type="button" class="insp-edit-btn">Pick New Waypoints</button>
        <button id="btn-ed-road-detour" type="button" class="insp-edit-btn secondary" title="Draft a smooth +15 m midpoint detour in Stage 5 Blueprint">Draft +15 m Detour</button>
      </div>
    `;
    box.hidden = false;
    $('btn-ed-road-reroute')?.addEventListener('click', () => {
      S.rerouteTarget = { type: 'road', id: hit.id };
      setTool('reroute_road');
      log(`Click 2+ waypoints on the map to reroute Haul Road ${hit.id}, then press Enter or Finish.`);
    });
    $('btn-ed-road-detour')?.addEventListener('click', async () => {
      if (pts.length < 2) return;
      const a = pts[0], b = pts[pts.length - 1];
      const mx = (a[0] + b[0]) * 0.5, my = (a[1] + b[1]) * 0.5;
      const dx = b[0] - a[0], dy = b[1] - a[1];
      const d = Math.hypot(dx, dy) || 1;
      const nx = Math.max(8, Math.min(S.nx * S.cell - 8, mx - (dy / d) * 15));
      const ny = Math.max(8, Math.min(S.ny * S.cell - 8, my + (dx / d) * 15));
      await callTool('reroute_haul_road', {
        road_id: hit.id,
        points: [a, [Number(nx.toFixed(1)), Number(ny.toFixed(1))], b],
        staged_blueprint: true,
      });
      lastInspActionKey = '';
    });
  } else if (hit.type === 'water_pipe') {
    const pts = Array.isArray(it.points) ? it.points : [];
    const curLen = Number(it.length_m || 0);
    box.innerHTML = `
      <div class="insp-edit-title">Reroute Water Pipe ${hit.id} (Stage 5 Blueprint)</div>
      <div class="insp-delta-preview">Current length ${curLen.toFixed(0)} m · Pick 2+ new waypoints to stage a Stage 5 pipe reroute.</div>
      <div class="insp-edit-row">
        <button id="btn-ed-pipe-reroute" type="button" class="insp-edit-btn">Pick New Waypoints</button>
        <button id="btn-ed-pipe-detour" type="button" class="insp-edit-btn secondary" title="Draft a smooth +15 m midpoint detour in Stage 5 Blueprint">Draft +15 m Detour</button>
      </div>
    `;
    box.hidden = false;
    $('btn-ed-pipe-reroute')?.addEventListener('click', () => {
      S.rerouteTarget = { type: 'water_pipe', id: hit.id };
      setTool('reroute_water_pipe');
      log(`Click 2+ waypoints on the map to reroute Water Pipe ${hit.id}, then press Enter or Finish.`);
    });
    $('btn-ed-pipe-detour')?.addEventListener('click', async () => {
      if (pts.length < 2) return;
      const a = pts[0], b = pts[pts.length - 1];
      const mx = (a[0] + b[0]) * 0.5, my = (a[1] + b[1]) * 0.5;
      const dx = b[0] - a[0], dy = b[1] - a[1];
      const d = Math.hypot(dx, dy) || 1;
      const nx = Math.max(8, Math.min(S.nx * S.cell - 8, mx - (dy / d) * 15));
      const ny = Math.max(8, Math.min(S.ny * S.cell - 8, my + (dx / d) * 15));
      await callTool('reroute_water_pipe', {
        pipe_id: hit.id,
        points: [a, [Number(nx.toFixed(1)), Number(ny.toFixed(1))], b],
        staged_blueprint: true,
      });
      lastInspActionKey = '';
    });
  } else {
    box.hidden = true;
    box.innerHTML = '';
  }
}

function renderInspector(hit, pinned = false) {
  const card = $('map-inspector');
  if (!card) return;
  if (!hit) {
    card.hidden = true;
    card.classList.remove('pinned');
    renderInspectorActions(null, false);
    updateNetworkHighlight(null, false);
    return;
  }
  const info = describeComponent(hit);
  if (pinned) {
    const net = computeConnectedNetwork(hit);
    const parts = [];
    if (net.upNames.length) parts.push(`Up: ${net.upNames.slice(0, 3).join(', ')}`);
    if (net.downNames.length) parts.push(`Down: ${net.downNames.slice(0, 3).join(', ')}`);
    if (parts.length) info.rows.push(['Flow Network', parts.join(' → ')]);
  }
  if ($('insp-title')) $('insp-title').textContent = pinned ? `${info.title} (pinned)` : info.title;
  const body = $('insp-rows');
  if (body) {
    body.replaceChildren();
    for (const [k, v] of info.rows) {
      const dt = document.createElement('dt');
      dt.textContent = String(k ?? '');
      const dd = document.createElement('dd');
      dd.textContent = String(v ?? '');
      body.append(dt, dd);
    }
  }
  card.classList.toggle('pinned', pinned);
  card.hidden = false;
  // Never overlap the top-center System Feedback banner when both are open
  const fb = $('feedback-strip');
  const fbOff = (fb && !fb.hidden) ? Math.min(82, Math.ceil(fb.getBoundingClientRect().height) + 10) : 0;
  card.style.top = fbOff > 0 ? `calc(var(--top-offset) + ${fbOff}px)` : '';
  renderInspectorActions(hit, pinned);
  updateNetworkHighlight(hit, pinned);
}

function refreshPinnedInspector() {
  if (!S.pinnedInspect) return;
  const resolved = resolveHitItem(S.pinnedInspect);
  if (resolved) renderInspector(resolved, true);
  else {
    S.pinnedInspect = null;
    renderInspector(null, false);
  }
}

$('btn-insp-close')?.addEventListener('click', () => {
  S.pinnedInspect = null;
  renderInspector(null, false);
});

let lastCfChartKey = '';
function renderCashflowChart(history, budget, cashBal, fmtUsdM) {
  const svg = $('cashflow-chart');
  if (!svg) return;
  const pts = Array.isArray(history) && history.length
    ? history
    : [{ t_h: 0, cash: cashBal }];
  const key = `${budget}:${cashBal}:${pts.length}:${pts[pts.length - 1]?.cash}`;
  if (key === lastCfChartKey) return;
  lastCfChartKey = key;

  const W = 230, H = 68, padX = 4, padY = 6;
  const vals = pts.map((p) => Number(p.cash ?? 0));
  vals.push(budget, cashBal);
  let yMin = Math.min(...vals, 0);
  let yMax = Math.max(...vals, budget * 1.05, 1e6);
  if (yMax - yMin < 1e5) { yMin -= 5e4; yMax += 5e4; }

  const toY = (v) => H - padY - ((v - yMin) / (yMax - yMin)) * (H - 2 * padY);
  const n = pts.length;
  const poly = pts.map((p, idx) => {
    const x = n === 1 ? W - padX : padX + (idx / (n - 1)) * (W - 2 * padX);
    return `${x.toFixed(1)},${toY(Number(p.cash ?? 0)).toFixed(1)}`;
  });
  if (n === 1) poly.unshift(`${padX.toFixed(1)},${toY(Number(pts[0].cash ?? 0)).toFixed(1)}`);

  const yBudget = toY(budget);
  const yZero = toY(0);
  const lineCol = cashBal < 0 ? '#f87171' : (cashBal >= budget ? '#34d399' : '#facc15');
  const zeroLine = yMin < 0
    ? `<line x1="${padX}" y1="${yZero.toFixed(1)}" x2="${W - padX}" y2="${yZero.toFixed(1)}" stroke="#ef4444" stroke-opacity="0.45" stroke-width="1" stroke-dasharray="2,2"/>`
    : '';
  svg.innerHTML =
    zeroLine +
    `<line x1="${padX}" y1="${yBudget.toFixed(1)}" x2="${W - padX}" y2="${yBudget.toFixed(1)}" stroke="#94a3b8" stroke-opacity="0.55" stroke-width="1" stroke-dasharray="3,3"/>` +
    `<polyline fill="none" stroke="${lineCol}" stroke-width="2" points="${poly.join(' ')}"/>`;

  if ($('cf-lbl-min')) $('cf-lbl-min').textContent = fmtUsdM(yMin);
  if ($('cf-lbl-max')) $('cf-lbl-max').textContent = fmtUsdM(yMax);
  const stEl = $('cf-lbl-status');
  if (stEl) {
    if (cashBal < 0) { stEl.textContent = 'Over budget'; stEl.className = 'neg'; }
    else if (cashBal > budget + 1) { stEl.textContent = 'Paid back!'; stEl.className = 'pos'; }
    else if (cashBal < budget - 1) { stEl.textContent = `${fmtUsdM(budget - cashBal)} spent`; stEl.className = 'muted'; }
    else { stEl.textContent = 'Seed funded'; stEl.className = 'muted'; }
  }
}

function updateHud(state) {
  const s = state.stats || {};
  const tNow = typeof state.time === 'number' ? state.time : Number(s.sim_time_s ?? S.simTime ?? 0);
  $('clock').textContent = clock(tNow);
  S.simTime = tNow;
  $('s-dug').textContent = `${fmt(s.tonnes_dug)} t`;
  $('s-dumped').textContent = `${fmt(s.tonnes_dumped)} t`;
  $('s-ontruck').textContent = `${fmt(s.tonnes_on_trucks)} t`;
  $('s-loads').textContent = fmt(s.loads);
  $('s-tph').textContent = `${fmt(s.productivity_tph)} t/h`;
  $('s-util').textContent = `${fmt(s.excavator_utilisation * 100)}%`;
  $('s-queue').textContent = `${fmt(s.avg_queue_min_per_load, 1)} min`;
  $('s-pit').textContent = `${fmt(s.pit_progress * 100, 1)}%${s.pit_complete ? ' (done)' : ''}`;
  $('s-pitbar').style.width = `${Math.min(100, s.pit_progress * 100)}%`;
  $('s-bench').textContent = s.pit_benches ? `${s.pit_bench} / ${s.pit_benches}` : '–';
  if ($('s-pit-slope')) {
    $('s-pit-slope').textContent = s.overall_slope_deg != null ? `${Number(s.overall_slope_deg).toFixed(1)}°` : '–';
  }
  const fosEl = $('s-pit-fos');
  if (fosEl) {
    if (s.wall_fos != null) {
      const st = String(s.stability_status || 'safe');
      fosEl.textContent = `FoS ${Number(s.wall_fos).toFixed(2)} (${st.toUpperCase()})`;
      fosEl.title = `Pore pressure ratio ru = ${Number(s.pore_pressure_ru ?? 0.05).toFixed(2)} (keep Pit dewatering ON to maintain wall FoS)`;
      fosEl.className = st === 'safe' ? 'pos' : (st === 'caution' ? 'warn' : 'neg');
    } else {
      fosEl.textContent = '–';
      fosEl.className = '';
    }
  }
  $('s-bank').textContent = `${fmt(s.pit_removed_bank_m3)} m³`;
  if ($('s-topsoil-t')) $('s-topsoil-t').textContent = `${fmt(s.topsoil_stripped_t ?? 0)} t`;
  if ($('s-freedig-m3')) $('s-freedig-m3').textContent = `${fmt(s.free_dig_bank_m3 ?? 0)} m³`;
  const rd = s.readiness || {};
  S.lastReadiness = rd;
  $('chk-seq-drill')?.classList.toggle('done', Boolean(rd.drilled_ready));
  $('chk-seq-topsoil-fac')?.classList.toggle('done', Boolean(rd.has_pit && rd.has_topsoil_pile && rd.topsoil_connected));
  $('chk-seq-topsoil-strip')?.classList.toggle('done', Boolean(rd.topsoil_stripped));
  if ($('chk-seq-topsoil-strip')) {
    const tsOps = state.topsoil_ops;
    if (tsOps && tsOps.active && !rd.topsoil_stripped) {
      const pct = Math.round(Number(tsOps.progress || 0) * 100);
      $('chk-seq-topsoil-strip').textContent = `3. Stripping topsoil (${pct}% · ${fmt(tsOps.stripped_t)}/${fmt(tsOps.target_t)} t)…`;
    } else {
      $('chk-seq-topsoil-strip').textContent = '3. Strip topsoil (0.5 m, free-dig)';
    }
  }
  $('chk-seq-ob')?.classList.toggle('done', Boolean(rd.has_waste_dump && rd.waste_connected && rd.overburden_ready));
  $('chk-seq-assign')?.classList.toggle('done', Boolean(rd.assigned));
  $('chk-seq-process')?.classList.toggle('done', Boolean(rd.has_plant && rd.conveyor_connected && rd.pipeline_connected));
  const seqSteps = [
    Boolean(rd.drilled_ready),
    Boolean(rd.has_pit && rd.has_topsoil_pile && rd.topsoil_connected),
    Boolean(rd.topsoil_stripped),
    Boolean(rd.has_waste_dump && rd.waste_connected && rd.overburden_ready),
    Boolean(rd.assigned),
    Boolean(rd.has_plant && rd.conveyor_connected && rd.pipeline_connected),
  ];
  const seqDoneCount = seqSteps.filter(Boolean).length;
  const seqAllDone = seqDoneCount === seqSteps.length;
  const seqSec = $('sec-sequence');
  if ($('s-seq-badge')) $('s-seq-badge').textContent = seqAllDone ? '✓ 6/6' : `${seqDoneCount}/6`;
  if (seqSec) {
    seqSec.classList.toggle('all-done', seqAllDone);
    if (seqAllDone && !S.seqAutoCollapsed) {
      seqSec.open = false;
      S.seqAutoCollapsed = true;
    } else if (!seqAllDone && S.seqAutoCollapsed) {
      seqSec.open = true;
      S.seqAutoCollapsed = false;
    }
  }
  const btnAuto = $('btn-autoroute-roads');
  if (btnAuto) {
    const needTopsoilRoad = Boolean(rd.has_pit && rd.has_topsoil_pile && !rd.topsoil_connected);
    const needWasteRoad = Boolean(rd.has_pit && rd.has_waste_dump && !rd.waste_connected);
    const anyDumpUnlinked = Boolean(
      rd.has_pit && (S.lastLayout?.dumps || []).some((d) => !d.tip_point)
    );
    const showAuto = (needTopsoilRoad || needWasteRoad || anyDumpUnlinked) && !state.pending;
    btnAuto.hidden = !showAuto;
  }
  S.assigned = Boolean(rd.assigned);
  if (typeof s.pass_time_s === 'number' && s.pass_time_s > 0) S.passTime = s.pass_time_s;
  $('s-blasted-bank').textContent = `${fmt(s.blasted_in_place_m3 ?? 0)} m³`;
  $('s-blasted-loose').textContent = `${fmt(s.blasted_in_place_loose_m3 ?? 0)} m³`;
  $('s-explosives').textContent = `${fmt(s.explosives_kg ?? 0)} kg`;
  $('s-dump').textContent = `${fmt(s.dump_loose_m3)} m³`;
  $('s-mb').textContent = `${Math.abs(s.mass_balance_error_t) < 1e-6 ? '0' : s.mass_balance_error_t.toExponential(1)} t`;
  if (typeof s.cutoff_grade_gt === 'number') S.cutoffGrade = s.cutoff_grade_gt;
  if (s.deposit) {
    S.deposit = s.deposit;
    S.gradeUnit = s.grade_unit || 'g/t';
    S.defaultRoute = s.default_route || 'cil';
    const selDep = $('sel-deposit');
    if (selDep && document.activeElement !== selDep) selDep.value = s.deposit;
    const lblCo = $('lbl-cutoff');
    if (lblCo) lblCo.textContent = `Cutoff (${S.gradeUnit})`;
  }
  $('s-cutoff').textContent = `${fmt(s.cutoff_grade_gt ?? 0.8, 2)} ${S.gradeUnit}`;
  $('s-ore-dumped').textContent = `${fmt(s.ore_dumped_t ?? 0)} t`;
  $('s-waste-dumped').textContent = `${fmt(s.waste_dumped_t ?? 0)} t`;

  // Phase 10 + V62 Click-to-Focus Live Cause -> Effect -> Engineering Fix System Feedback Strip
  const fbStrip = $('feedback-strip');
  if (fbStrip) {
    const alerts = Array.isArray(s.feedback_alerts) ? s.feedback_alerts : [];
    S.lastAlerts = alerts;
    if (!alerts.length) {
      fbStrip.hidden = true;
      fbStrip.innerHTML = '';
    } else {
      fbStrip.hidden = false;
      const shown = alerts.slice(0, 2);
      const html = shown.map((a, idx) => {
        const sev = a.severity === 'halt' ? 'halt' : (a.severity === 'throttle' ? 'throttle' : 'info');
        const tag = sev === 'halt' ? 'HALT' : (sev === 'throttle' ? 'THROTTLE' : 'ADVISOR');
        const body = (a.cause && a.effect)
          ? `<span class="fb-link">${escHtml(a.source)} → ${escHtml(a.target)}</span>` +
            `<span class="fb-cause">${escHtml(a.cause)}</span>` +
            `<span class="fb-arrow">→</span>` +
            `<span class="fb-effect">${escHtml(a.effect)}</span>`
          : `<span class="fb-link">${escHtml(a.source)} → ${escHtml(a.target)}:</span> <span>${escHtml(a.message)}</span>`;
        const fix = a.fix ? `<span class="fb-fix">Fix: ${escHtml(a.fix)}</span>` : '';
        return `<div class="fb-pill fb-${sev} fb-clickable" role="button" tabindex="0" data-alert-idx="${idx}" title="Click to glide camera to bottleneck &amp; open Inspector fix drawer"><span class="fb-tag">${tag}</span><div class="fb-body">${body} ${fix}</div><span class="fb-focus-chip">↗ Focus</span></div>`;
      }).join('');
      const extra = alerts.length > 2 ? `<div class="fb-more">+${alerts.length - 2} more active feedback loop${alerts.length - 2 > 1 ? 's' : ''}</div>` : '';
      fbStrip.innerHTML = html + extra;
    }
    for (const pid of ['event-modal', 'mentor-panel', 'bp-schedule-panel', 'bp-compare-panel', 'scorecard-panel', 'campaign-panel', 'water-diagram-panel']) {
      positionPanelBelowFeedback($(pid));
    }
  }
  const campBtn = $('btn-campaign-open');
  if (campBtn) {
    const ms = s.mission_status;
    if (ms && ms.number) {
      const st = '★'.repeat(ms.stars || 0) + '☆'.repeat(Math.max(0, 3 - (ms.stars || 0)));
      campBtn.textContent = ms.completed ? `M${ms.number}: ${st} PASS!` : `M${ms.number}: ${st}`;
      campBtn.classList.toggle('mission-passed', Boolean(ms.completed));
      campBtn.title = ms.completed
        ? `Mission ${ms.number} (${ms.title}) passed! Click to claim stars & unlock next mission.`
        : `Mission ${ms.number} (${ms.title}): ${ms.passed_count}/${ms.total_criteria} criteria met — click to view rubric.`;
    } else {
      campBtn.textContent = 'Campaign';
      campBtn.classList.remove('mission-passed');
      campBtn.title = 'Open Campaign Missions & Geology Seed Selector';
    }
  }
  $('s-strip').textContent = s.strip_ratio != null ? `${fmt(s.strip_ratio, 2)} : 1` : '–';
  const gradeTxt = S.deposit === 'copper'
    ? `${fmt(s.ore_cu_pct ?? 0, 2)}% Cu`
    : (S.deposit === 'iron'
      ? `${fmt(s.ore_fe_pct ?? 0, 1)}% Fe`
      : `${fmt(s.ore_grade_gt ?? 0, 2)} g/t`);
  $('s-ore-grade').textContent = gradeTxt;
  $('s-gold-oz').textContent = `${fmt(s.ore_gold_oz ?? 0, 1)} oz`;
  const gErr = s.gold_balance_error_g ?? 0;
  $('s-gold-err').textContent = `${Math.abs(gErr) < 1e-6 ? '0' : gErr.toExponential(1)} g`;

  const fmtUsd = (v) => `${v < 0 ? '-' : ''}$${fmt(Math.abs(v))}`;
  const fmtUsdM = (v) => {
    const a = Math.abs(v);
    const sign = v < 0 ? '-' : '';
    if (a >= 1e6) return `${sign}$${(a / 1e6).toFixed(2)}M`;
    if (a >= 1e3) return `${sign}$${(a / 1e3).toFixed(0)}k`;
    return `${sign}$${fmt(a)}`;
  };
  const budget = Number(s.investor_budget_usd ?? 25000000);
  const cashBal = Number(s.cash_balance_usd ?? budget);
  const capex = Number(s.capex_usd ?? 0);
  const drillCost = Number(s.drilling_cost_usd ?? 0);
  const drillM = Number(s.drilled_metres ?? 0);
  const projCf = Number(s.project_cashflow_usd ?? 0);

  const cashEl = $('s-cash-balance');
  const cashText = fmtUsd(cashBal);
  const cashPos = cashBal >= budget && budget > 0;
  const cashNeg = cashBal < 0;
  for (const el of [cashEl, $('s-cash-summary'), $('s-cash-pill')]) {
    if (!el) continue;
    el.textContent = cashText;
    el.classList.toggle('pos', cashPos);
    el.classList.toggle('neg', cashNeg);
  }
  const bBar = $('s-budget-bar');
  if (bBar) {
    const pct = budget > 0 ? Math.max(0, Math.min(100, (cashBal / budget) * 100)) : 0;
    bBar.style.width = `${pct}%`;
    bBar.classList.toggle('neg', cashBal < 0);
    bBar.classList.toggle('warn', cashBal >= 0 && pct < 35);
  }
  if ($('s-budget')) $('s-budget').textContent = fmtUsd(budget);
  const inpB = $('inp-budget-m');
  if (inpB && document.activeElement !== inpB) {
    inpB.value = String(Number((budget / 1e6).toFixed(2)));
  }
  if ($('s-drill-cost')) {
    $('s-drill-cost').textContent = drillM > 0 ? `${fmtUsd(drillCost)} (${fmt(drillM)} m)` : '$0';
  }
  const capEl = $('s-capex');
  if (capEl) {
    capEl.textContent = fmtUsd(capex);
    capEl.title = `Plant ${fmtUsd(s.plant_capex_usd ?? 0)} · TSF ${fmtUsd(s.tsf_capex_usd ?? 0)} · ` +
      `PAF ${fmtUsd(s.paf_capex_usd ?? 0)} · Roads ${fmtUsd(s.road_capex_usd ?? 0)} · ` +
      `Conveyors ${fmtUsd(s.conveyor_capex_usd ?? 0)} · Pipelines ${fmtUsd(s.pipeline_capex_usd ?? 0)} · ` +
      `Water Infra ${fmtUsd(s.water_infra_capex_usd ?? 0)} · ` +
      `Equipment ${fmtUsd(s.equipment_capex_usd ?? 0)}`;
  }
  const exCnt = Number(s.excavators ?? 1);
  const bTier = Number(s.bucket_upgrade_level ?? 0);
  if ($('s-ex-count')) $('s-ex-count').textContent = String(exCnt);
  if ($('s-bucket-tier')) $('s-bucket-tier').textContent = `T${bTier}`;
  if ($('btn-buy-excavator')) $('btn-buy-excavator').disabled = exCnt >= 6;
  if ($('btn-buy-truck')) $('btn-buy-truck').disabled = !S.assigned || (s.trucks ?? 0) >= 50;
  if ($('btn-buy-bucket')) {
    $('btn-buy-bucket').disabled = bTier >= 3;
    $('btn-buy-bucket').textContent = bTier >= 3 ? 'MAX' : '+$0.6M';
  }
  if ($('btn-buy-plant-exp')) $('btn-buy-plant-exp').disabled = !rd.has_plant;
  const pcfEl = $('s-project-cf');
  if (pcfEl) {
    pcfEl.textContent = fmtUsd(projCf);
    pcfEl.classList.toggle('pos', projCf > 0);
    pcfEl.classList.toggle('neg', projCf < 0);
  }
  if ($('s-npv-irr')) {
    const npv = Number(s.npv_usd ?? 0);
    const irr = s.irr_pct != null ? `${Number(s.irr_pct).toFixed(1)}%` : '–';
    $('s-npv-irr').textContent = `${fmtUsdM(npv)} · ${irr}`;
    $('s-npv-irr').className = npv > 0 ? 'pos' : (npv < 0 ? 'neg' : '');
  }
  if ($('s-closure-bond')) $('s-closure-bond').textContent = fmtUsd(Number(s.closure_bond_usd ?? 0));
  if ($('s-rehab-pct')) {
    const rp = Number(s.rehab_pct ?? 0);
    const wr = Number(s.waste_rehab_pct ?? rp);
    const hasWaste = Number(s.waste_dump_area_m2 ?? 0) > 0;
    $('s-rehab-pct').textContent = hasWaste ? `${wr.toFixed(0)}% dumps (${rp.toFixed(1)}% site)` : `${rp.toFixed(1)}%`;
    $('s-rehab-pct').className = (rp > 0 || wr > 0) ? 'pos' : '';
  }
  // Phase 16: Engineering & Sustainability HUD + Engineer View + 3D Optimised Pit Shell
  if ($('s-carbon-rating')) {
    const cr = String(s.carbon_rating || 'A (Low Carbon)');
    $('s-carbon-rating').textContent = cr;
    $('s-carbon-rating').className = cr.startsWith('A') ? 'pos' : (cr.startsWith('C') ? 'neg' : 'warn');
  }
  if ($('s-blast-p80')) $('s-blast-p80').textContent = `${Number(s.blast_p80_mm ?? 185).toFixed(0)} mm`;
  if ($('sel-dispatch-mode') && document.activeElement !== $('sel-dispatch-mode') && s.dispatch_mode) {
    $('sel-dispatch-mode').value = s.dispatch_mode;
  }
  if ($('s-co2-total')) $('s-co2-total').textContent = `${fmt(s.total_co2_t ?? 0, 1)} t`;
  if ($('s-co2-s12')) $('s-co2-s12').textContent = `${fmt(s.scope1_co2_t ?? 0, 1)} / ${fmt(s.scope2_co2_t ?? 0, 1)} t`;
  if ($('s-diesel')) $('s-diesel').textContent = `${fmt(s.diesel_total_l ?? 0, 0)} L`;
  if ($('s-mill-kwh')) $('s-mill-kwh').textContent = `${fmt(s.mill_kwh_per_t ?? 0, 1)} kWh/t`;
  if ($('s-max-grade')) $('s-max-grade').textContent = `${Number(s.max_route_grade_pct ?? 0).toFixed(1)}%`;
  updateOptimalPitShellVisual(s.optimal_pit_shell || null);
  updateNewsTicker(s.news_events || null);
  renderCashflowChart(s.cashflow_history, budget, cashBal, fmtUsdM);

  const pStEl = $('s-plant-state');
  const rawPst = s.plant_state || 'none';
  S.plantRunning = rawPst === 'running';
  const prettyPst = rawPst === 'needs_conveyor'
    ? 'needs Ore Conveyor'
    : (rawPst === 'needs_pipeline' ? 'needs Slurry Pipe' : rawPst);
  pStEl.textContent = rawPst !== 'none'
    ? `${prettyPst} (${fmt(s.plant_rate_tpd ?? 0)} t/d)` : 'none';
  pStEl.classList.toggle('warn', rawPst === 'needs_conveyor' || rawPst === 'needs_pipeline' || rawPst === 'starved');
  pStEl.classList.toggle('pos', rawPst === 'running');
  $('s-milled').textContent = `${fmt(s.ore_processed_t ?? 0)} t`;
  $('s-poured-oz').textContent = `${fmt(s.gold_recovered_oz ?? 0, 1)} oz`;
  $('s-cu-rec').textContent = `${fmt(s.cu_recovered_t ?? 0, 1)} t`;
  $('s-fe-rec').textContent = `${fmt(s.fe_recovered_t ?? 0)} t`;
  $('s-revenue').textContent = fmtUsd(s.revenue_usd ?? 0);
  if ($('s-mine-haul-cost')) {
    $('s-mine-haul-cost').textContent = fmtUsd((s.mining_cost_usd ?? 0) + (s.haul_cost_usd ?? 0));
  }
  if ($('s-blast-mill-cost')) {
    $('s-blast-mill-cost').textContent = fmtUsd((s.blasting_cost_usd ?? 0) + (s.processing_cost_usd ?? 0));
  }
  $('s-opex').textContent = fmtUsd(s.total_cost_usd ?? 0);
  $('s-ard-cost').textContent = fmtUsd(s.ard_treatment_cost_usd ?? 0);
  const cf = s.net_cashflow_usd ?? 0;
  const cfEl = $('s-cashflow');
  cfEl.textContent = fmtUsd(cf);
  cfEl.classList.toggle('pos', cf > 0);
  cfEl.classList.toggle('neg', cf < 0);
  $('s-cpo').textContent = s.cost_per_oz_usd != null ? `$${fmt(s.cost_per_oz_usd)}/oz` : '–';

  $('s-tsf-solids').textContent = `${fmt(s.tsf_solids_t ?? 0)} t`;
  $('s-tsf-pond').textContent = `${fmt(s.tsf_pond_m3 ?? 0)} m³`;
  $('s-tsf-fb').textContent = s.tsf_freeboard_m != null ? `${fmt(s.tsf_freeboard_m, 1)} m` : '–';
  if ($('s-wponds')) $('s-wponds').textContent = `${fmt(s.water_ponds_m3 ?? 0)} m³`;
  if ($('s-runoff-in')) $('s-runoff-in').textContent = `${fmt(s.runoff_in_m3 ?? 0)} m³`;
  if ($('s-diverted')) $('s-diverted').textContent = `${fmt(s.diverted_runoff_m3 ?? 0)} m³`;
  if ($('s-evap-out')) $('s-evap-out').textContent = `${fmt(s.evaporation_m3 ?? 0)} m³`;
  if ($('s-convey-flow')) $('s-convey-flow').textContent = `${fmt((s.channel_flow_m3 ?? 0) + (s.pump_transfer_m3 ?? 0))} m³`;
  $('s-reclaim').textContent = `${fmt(s.reclaim_water_m3 ?? 0)} m³`;
  $('s-makeup').textContent = `${fmt(s.makeup_water_m3 ?? 0)} m³`;
  const pwEl = $('s-pit-water');
  const pwVol = Number(s.pit_water_m3 ?? 0);
  const pwDepth = Number(s.pit_water_depth_m ?? 0);
  pwEl.textContent = pwDepth > 0.05 ? `${fmt(pwVol)} m³ (${pwDepth.toFixed(1)} m)` : `${fmt(pwVol)} m³`;
  pwEl.classList.toggle('warn', pwDepth >= 0.5 && pwDepth < 3.0);
  pwEl.classList.toggle('neg', pwDepth >= 3.0);
  if ($('s-pit-overflow')) {
    const ov = Number(s.overflow_to_pit_m3 ?? 0);
    $('s-pit-overflow').textContent = `${fmt(ov)} m³`;
    $('s-pit-overflow').classList.toggle('warn', ov > 10);
  }
  $('s-river').textContent = `${fmt(s.river_discharge_m3 ?? 0)} m³`;
  if ($('inp-rain') && document.activeElement !== $('inp-rain') && typeof s.rainfall_mm_day === 'number') {
    $('inp-rain').value = String(s.rainfall_mm_day);
  }
  if ($('inp-evap') && document.activeElement !== $('inp-evap') && typeof s.evaporation_mm_day === 'number') {
    $('inp-evap').value = String(s.evaporation_mm_day);
  }
  const chkZd = $('chk-zero-discharge');
  if (chkZd && !zeroDischargePending && typeof s.zero_discharge === 'boolean') {
    chkZd.checked = s.zero_discharge;
  }
  S.lastStats = s;
  if (state.water_network) {
    S.lastWaterNetwork = state.water_network;
    const wbPanel = $('water-diagram-panel');
    if (wbPanel && !wbPanel.hidden) renderWaterBalanceDiagram(state.water_network);
  }
  updatePitLakeVisual(s);
  if (S.pinnedInspect) refreshPinnedInspector();
  $('s-naf-waste').textContent = `${fmt(s.naf_waste_t ?? 0)} t`;
  $('s-paf-seg').textContent = `${fmt(s.paf_waste_segregated_t ?? 0)} t`;
  $('s-paf-unseg').textContent = `${fmt(s.paf_waste_unsegregated_t ?? 0)} t`;
  $('s-ard-acid').textContent = `${fmt(s.ard_acidity_kg ?? 0)} kg`;
  $('s-lime').textContent = `${fmt(s.lime_consumed_kg ?? 0)} kg`;
  const unt = s.ard_untreated_kg ?? 0;
  const untEl = $('s-ard-untreat');
  untEl.textContent = `${fmt(unt)} kg`;
  untEl.classList.toggle('neg', unt > 0.1);
  const wErr = s.water_balance_error_m3 ?? 0;
  $('s-w-err').textContent = `${Math.abs(wErr) < 1e-6 ? '0' : wErr.toExponential(1)} m³`;
  const chkDew = $('chk-dewater');
  if (chkDew && !dewaterPending && typeof s.dewatering_on === 'boolean') {
    chkDew.checked = s.dewatering_on;
  }
  const chkArd = $('chk-ard-treat');
  if (chkArd && !ardTreatPending && typeof s.ard_treatment_on === 'boolean') {
    chkArd.checked = s.ard_treatment_on;
  }

  S.running = Boolean(state.running);
  const btn = $('btn-play');
  btn.textContent = state.running ? '⏸ Pause' : '▶ Start';
  btn.classList.toggle('running', state.running);
  const sel = $('sel-speed');
  if (sel && document.activeElement !== sel && typeof state.speed === 'number') {
    const spdStr = String(state.speed);
    const hasPreset = [...sel.options].some((o) => o.id !== 'opt-speed-custom' && Number(o.value) === state.speed);
    let customOpt = $('opt-speed-custom');
    if (hasPreset) {
      if (customOpt) customOpt.remove();
      sel.value = spdStr;
    } else {
      if (!customOpt) {
        customOpt = document.createElement('option');
        customOpt.id = 'opt-speed-custom';
        sel.appendChild(customOpt);
      }
      customOpt.value = spdStr;
      customOpt.textContent = `${state.speed}x`;
      sel.value = spdStr;
    }
  }
  // Populate pinned 3-Pillar Live Engineering Flow Summary (Material | Water | Cashflow — compact, zero truncation!)
  if ($('fp-mat-main')) {
    const dugT = Number(s.tonnes_dug ?? 0);
    const dugTxt = dugT >= 1000 ? `${(dugT / 1000).toFixed(1)}kt` : `${fmt(dugT)} t`;
    $('fp-mat-main').textContent = dugTxt;
    const romDump = (S.lastLayout?.dumps || []).find((d) => d.kind === 'ore');
    const romPct = romDump ? Math.round(Math.min(100, Number(romDump.fill_pct ?? 0) * 100)) : 0;
    const fmtK = (v) => (v >= 1000 ? `${(v / 1000).toFixed(1)}k` : `${Math.round(v)}`);
    let subTxt = `ROM ${romPct}%`;
    if (Number(s.fe_recovered_t ?? 0) > 0) {
      subTxt = `${fmtK(Number(s.fe_recovered_t))}t Fe`;
    } else if (Number(s.cu_recovered_t ?? 0) > 0 && Number(s.gold_recovered_oz ?? 0) <= 0) {
      subTxt = `${fmtK(Number(s.cu_recovered_t))}t Cu`;
    } else if (Number(s.gold_recovered_oz ?? 0) > 0) {
      subTxt = `${fmtK(Number(s.gold_recovered_oz))}oz Au`;
    }
    $('fp-mat-sub').textContent = subTxt;
  }
  if ($('fp-wat-main')) {
    const totSiteW = Number(s.pit_water_m3 ?? 0) + Number(s.water_ponds_m3 ?? 0);
    $('fp-wat-main').textContent = totSiteW >= 1000 ? `${(totSiteW / 1000).toFixed(1)}k m³` : `${fmt(totSiteW)} m³`;
    const fbTxt = typeof s.tsf_freeboard_m === 'number' && (S.lastLayout?.tsfs?.length || 0) > 0
      ? `FB ${s.tsf_freeboard_m.toFixed(1)}m`
      : `Sump ${Number(s.pit_water_depth_m ?? 0).toFixed(1)}m`;
    $('fp-wat-sub').textContent = fbTxt;
  }
  if ($('fp-fin-main')) {
    const cash = Number(s.cash_balance_usd ?? 0);
    const net = Number(s.net_cashflow_usd ?? 0);
    const fmtM = (v) => (Math.abs(v) >= 1e6 ? `${v < 0 ? '-' : ''}$${(Math.abs(v) / 1e6).toFixed(1)}M` : `${v < 0 ? '-' : ''}$${Math.round(Math.abs(v) / 1000)}k`);
    $('fp-fin-main').textContent = fmtM(cash);
    $('fp-fin-sub').textContent = `${net >= 0 ? '+' : ''}${fmtM(net)}`;
  }

  // Update Interactive Beginner Guided Mission Bar (6 stages: Explore -> Pre-Strip -> Haul -> Process -> Water -> Living Expansion)
  const mgBox = $('mission-guide');
  if (mgBox) {
    const rdM = s.readiness || {};
    const stages = [
      { ok: Boolean(rdM.drilled_ready), title: 'Explore', goal: 'Drill ≥ 4 exploration holes (Explore → Drill Grid) to map the orebody', topic: 'expansion' },
      { ok: Boolean(rdM.topsoil_stripped && rdM.overburden_ready), title: 'Pre-Strip', goal: 'Strip 0.5 m topsoil to Topsoil Pile & click Free-Dig OB (0 kg explosives)', topic: 'geotech' },
      { ok: Number(s.tonnes_dug ?? 0) >= 2000, title: 'Haulage', goal: 'Click Start to mine & haul ≥ 2,000 t ore/waste with closed mass balance', topic: 'bottlenecks' },
      { ok: Number(s.ore_processed_t ?? 0) >= 200, title: 'Process', goal: 'Connect Ore Conveyor (+ Slurry Pipe for mills) to pour metal & earn revenue', topic: 'bottlenecks' },
      { ok: (S.lastLayout?.water_ponds?.length || 0) >= 1 && ((S.lastLayout?.pumps?.length || 0) >= 1 || (S.lastLayout?.tsfs?.length || 0) >= 1), title: 'Water', goal: 'Build a Water Pond + Pump/TSF to manage zero-discharge site water', topic: 'water' },
      { ok: Number(s.expansion_actions_count ?? 0) >= 1, title: 'Living Expansion', goal: 'Click any facility in Orbit mode to deepen Pit, add Lift, raise TSF, or set Pond setpoint', topic: 'expansion' },
    ];
    const doneN = stages.filter((st) => st.ok).length;
    const cur = stages.find((st) => !st.ok);
    const allDone = !cur;
    mgBox.classList.toggle('done', allDone);
    mgBox.dataset.topic = cur ? cur.topic : 'bottlenecks';
    if ($('mg-badge')) $('mg-badge').textContent = allDone ? '✓ Mission 6/6' : `Mission ${doneN + 1}/6`;
    if ($('mg-text')) $('mg-text').textContent = allDone ? 'Complete! Mine operating & expanded with 0.0 mass/water error.' : `${cur.title}: ${cur.goal}`;
    if ($('mg-bar-fill')) $('mg-bar-fill').style.width = `${Math.round((doneN / stages.length) * 100)}%`;
    const activeScen = String(s.active_scenario || '');
    for (const sb of document.querySelectorAll('.mg-scen')) {
      sb.classList.toggle('active', activeScen && sb.dataset.scenario === activeScen);
    }
  }
  const chkAutoBlast = $('chk-autoblast');
  if (chkAutoBlast && !autoBlastPending && typeof s.auto_blast === 'boolean') {
    chkAutoBlast.checked = s.auto_blast;
  }
  if (state.display) {
    const d = state.display;
    const prev = S.lastDisplay || {};
    if (typeof d.show_drillholes === 'boolean' && d.show_drillholes !== prev.show_drillholes) {
      S.showDrillholes = d.show_drillholes;
      S.drillholesKey = '';
      if ($('chk-drillholes')) $('chk-drillholes').checked = d.show_drillholes;
      updateDrillholes(S.lastLayout?.drillholes || []);
    }
    if (typeof d.show_drillhole_labels === 'boolean' && d.show_drillhole_labels !== prev.show_drillhole_labels) {
      document.body.classList.toggle('hide-dh-labels', !d.show_drillhole_labels);
      if ($('chk-dh-labels')) $('chk-dh-labels').checked = d.show_drillhole_labels;
    }
    if (typeof d.show_labels === 'boolean' && d.show_labels !== prev.show_labels) {
      document.body.classList.toggle('hide-labels', !d.show_labels);
      if ($('chk-labels')) $('chk-labels').checked = d.show_labels;
    }
    if (typeof d.subsurface_open === 'boolean' && d.subsurface_open !== prev.subsurface_open && prev.subsurface_open !== undefined) {
      setSubsurfaceOpen(d.subsurface_open);
    }
    if (typeof d.corelog_open === 'boolean' && d.corelog_open !== prev.corelog_open && prev.corelog_open !== undefined) {
      setCoreLogOpen(d.corelog_open);
    }
    if (typeof d.ground_opacity === 'number' && d.ground_opacity !== prev.ground_opacity && prev.ground_opacity !== undefined) {
      S.sub.groundOpacity = d.ground_opacity;
      if ($('rng-sub-opacity')) $('rng-sub-opacity').value = String(d.ground_opacity);
      if ($('val-sub-opacity')) $('val-sub-opacity').textContent = `${Math.round(d.ground_opacity * 100)}%`;
      applyTerrainSubsurfaceStyle();
    }
    if (typeof d.wireframe === 'boolean' && d.wireframe !== prev.wireframe && prev.wireframe !== undefined) {
      S.sub.wireframe = d.wireframe;
      if ($('chk-sub-wire')) $('chk-sub-wire').checked = d.wireframe;
      applyTerrainSubsurfaceStyle();
    }
    if (typeof d.collapse_dashboard === 'boolean' && d.collapse_dashboard !== prev.collapse_dashboard && prev.collapse_dashboard !== undefined) {
      setPanelCollapsed($('stats'), d.collapse_dashboard);
    }
    if (typeof d.collapse_toolbar === 'boolean' && d.collapse_toolbar !== prev.collapse_toolbar && prev.collapse_toolbar !== undefined) {
      setPanelCollapsed($('toolbar'), d.collapse_toolbar);
    }
    if (typeof d.collapse_console === 'boolean' && d.collapse_console !== prev.collapse_console && prev.collapse_console !== undefined) {
      setPanelCollapsed($('console'), d.collapse_console);
    }
    S.lastDisplay = { ...d };
  }
  if (Array.isArray(state.ui_actions) && state.ui_actions.length) {
    for (const act of state.ui_actions) {
      if (act && act.type === 'camera' && S.heights) {
        const tx = Number(act.x ?? (S.nx * S.cell) / 2);
        const ty = Number(act.y ?? (S.ny * S.cell) / 2);
        const tz = heightAt(tx, ty);
        const dist = Number(act.dist ?? 175);
        const targetVec = toV(tx, ty, tz);
        controls.target.copy(targetVec);
        const preset = act.preset || '';
        if (preset === 'top_down') {
          camera.position.set(targetVec.x, targetVec.y + Math.max(260, dist * 1.4), targetVec.z + 12);
        } else if (preset === 'overview') {
          camera.position.set(targetVec.x - 160, targetVec.y + 240, targetVec.z + 280);
        } else if (preset === 'north') {
          camera.position.set(targetVec.x, targetVec.y + dist * 0.65, targetVec.z - dist);
        } else if (preset === 'east') {
          camera.position.set(targetVec.x + dist, targetVec.y + dist * 0.65, targetVec.z);
        } else if (preset === 'west') {
          camera.position.set(targetVec.x - dist, targetVec.y + dist * 0.65, targetVec.z);
        } else {
          camera.position.set(targetVec.x - dist * 0.35, targetVec.y + dist * 0.72, targetVec.z + dist * 0.85);
        }
        controls.update();
        if (act.inspect) {
          const hit = resolveHitItem(act.inspect);
          if (hit) {
            S.pinnedInspect = { type: hit.type, id: hit.id };
            renderInspector(hit, true);
          }
        }
      }
    }
  }

  if ($('s-truck-count')) $('s-truck-count').textContent = String(s.trucks ?? state.trucks.filter((t) => !t.retiring).length);
  const btnMinus = $('btn-truck-minus');
  const btnPlus = $('btn-truck-plus');
  if (btnMinus) btnMinus.disabled = !S.assigned || (s.trucks ?? 0) <= 0;
  if (btnPlus) btnPlus.disabled = !S.assigned || (s.trucks ?? 0) >= 50;

  const items = state.trucks.map((t) => {
    const matTag = t.payload_t > 0 && t.material === 'ore'
      ? ' <span class="state st-ore">ore</span>'
      : (t.payload_t > 0 && t.material === 'paf' ? ' <span class="state st-paf">PAF</span>' : '');
    return `<li><span>T${Number(t.id)}${t.retiring ? ' (leaving)' : ''}</span>` +
      `<span>${fmt(t.payload_t)} t · ${Number(t.loads)} loads${matTag} <span class="state st-${escHtml(t.state)}">${escHtml(stateLabel(t.state))}</span></span></li>`;
  });
  const exList = Array.isArray(state.excavators) && state.excavators.length
    ? state.excavators
    : (state.excavator ? [{ id: 1, ...state.excavator }] : []);
  for (const ex of exList) {
    const exState = ex.state;
    const exClass = exState === 'loading' ? 'load' : (exState === 'waiting_for_blast' ? 'waiting_for_blast' : 'parked');
    items.push(`<li><span>EX${Number(ex.id ?? 1)}</span><span class="state st-${escHtml(exClass)}">${escHtml(stateLabel(exState))}</span></li>`);
  }
  $('fleet').innerHTML = items.join('');
}

// ---------------------------------------------------------------- console
function renderCampaignResults(ev) {
  const box = $('campaign-results');
  if (!box) return;
  box.replaceChildren();
  if (!ev || !ev.ok) {
    box.hidden = true;
    return;
  }
  box.hidden = false;
  const head = document.createElement('div');
  head.className = 'camp-res-head';
  const titleSpan = document.createElement('span');
  const isComplete = Boolean(ev.completed ?? ev.goal_met);
  titleSpan.textContent = `Mission ${ev.number}: ${ev.title} — ${isComplete ? 'COMPLETE!' : 'In Progress'}`;
  const starSpan = document.createElement('span');
  starSpan.className = 'camp-stars';
  starSpan.textContent = '★'.repeat(ev.stars || 0) + '☆'.repeat(Math.max(0, 3 - (ev.stars || 0)));
  head.append(titleSpan, starSpan);
  box.appendChild(head);

  const sum = document.createElement('div');
  sum.textContent = String(ev.summary || ev.goal_summary || '');
  box.appendChild(sum);

  for (const c of (ev.criteria || [])) {
    const passed = Boolean(c.passed ?? c.earned);
    const label = String(c.label || c.pillar || 'Goal');
    const actual = c.actual ? ` [${c.actual}]` : '';
    const why = String(c.why || c.reason || '');
    const row = document.createElement('div');
    row.className = `camp-crit-row ${passed ? 'earned' : 'missed'}`;
    row.textContent = `${passed ? '★' : '☆'} ${label}${actual}: ${why}`;
    box.appendChild(row);
  }
  if (ev.unlocked_next) {
    const unl = document.createElement('div');
    unl.className = 'camp-crit-row earned';
    unl.textContent = `Unlocked next mission: ${ev.unlocked_next}!`;
    box.appendChild(unl);
  }
}

async function openCampaignPanel(showResults = false) {
  const panel = $('campaign-panel');
  if (!panel) return;
  panel.hidden = false;
  positionPanelBelowFeedback(panel);
  if ($('camp-cur-seed') && S.lastStats?.geology_seed_code) {
    $('camp-cur-seed').textContent = S.lastStats.geology_seed_code;
  }
  const r = await callTool('list_campaign_missions', {});
  const list = r?.result?.missions || [];
  const grid = $('campaign-list');
  if (!grid) return;
  grid.replaceChildren();
  for (const m of list) {
    const card = document.createElement('div');
    card.className = `camp-card${m.active ? ' active' : ''}${m.unlocked ? '' : ' locked'}`;
    card.dataset.missionId = m.id;

    const head = document.createElement('div');
    head.className = 'camp-card-head';
    const title = document.createElement('span');
    title.className = 'camp-title';
    title.textContent = `M${m.number}. ${m.title}`;
    const stars = document.createElement('span');
    stars.className = 'camp-stars';
    stars.textContent = m.unlocked
      ? ('★'.repeat(m.best_stars || 0) + '☆'.repeat(Math.max(0, 3 - (m.best_stars || 0))))
      : 'Locked';
    head.append(title, stars);

    const tag = document.createElement('div');
    tag.className = 'camp-tagline';
    tag.textContent = `${m.subtitle || m.tagline || ''} (${m.seed_code})`;

    const goal = document.createElement('div');
    goal.className = 'camp-goal';
    goal.textContent = `Goal: ${m.primary_goal || m.primary_goal_text || ''}`;

    const actions = document.createElement('div');
    actions.className = 'camp-actions';
    const btnStart = document.createElement('button');
    btnStart.type = 'button';
    btnStart.className = 'mg-btn';
    btnStart.dataset.startMission = m.id;
    btnStart.disabled = !m.unlocked;
    btnStart.textContent = m.active ? 'Restart Mission' : (m.unlocked ? 'Start Mission' : 'Complete Previous');
    btnStart.addEventListener('click', async () => {
      const res = await callTool('start_campaign_mission', { mission_id: m.id });
      if (res?.ok !== false) {
        panel.hidden = true;
        if (res?.result?.student_tip) log(`Mission Tip: ${res.result.student_tip}`, 'agent');
      }
    });
    actions.appendChild(btnStart);

    if (m.active) {
      const btnEval = document.createElement('button');
      btnEval.type = 'button';
      btnEval.id = 'btn-campaign-eval';
      btnEval.className = 'mg-scen';
      btnEval.textContent = 'Check Score';
      btnEval.addEventListener('click', async () => {
        const evRes = await callTool('evaluate_campaign_mission', {});
        renderCampaignResults(evRes?.result || evRes);
        await openCampaignPanel(false);
      });
      actions.appendChild(btnEval);
    }

    card.append(head, tag, goal, actions);
    grid.appendChild(card);
  }
  if (showResults && S.lastStats?.active_mission_id) {
    const evRes = await callTool('evaluate_campaign_mission', {});
    renderCampaignResults(evRes?.result || evRes);
  }
}

$('btn-campaign-open')?.addEventListener('click', () => openCampaignPanel(true));
$('menu-campaign-missions')?.addEventListener('click', () => { closeMenus(); openCampaignPanel(true); });
$('btn-campaign-close')?.addEventListener('click', () => { if ($('campaign-panel')) $('campaign-panel').hidden = true; });
$('btn-seed-apply')?.addEventListener('click', async () => {
  const code = ($('inp-seed-code')?.value || '').trim();
  if (!code) return;
  const r = await callTool('set_geology_seed', { seed_code: code });
  if (r?.ok !== false && $('camp-cur-seed')) {
    $('camp-cur-seed').textContent = r?.result?.seed_code || code.toUpperCase();
  }
});
$('btn-seed-random')?.addEventListener('click', async () => {
  const rnd = Math.floor(100 + Math.random() * 8900);
  const code = `AU-EASY-${rnd}`;
  if ($('inp-seed-code')) $('inp-seed-code').value = code;
  const r = await callTool('set_geology_seed', { seed_code: code });
  if (r?.ok !== false && $('camp-cur-seed')) {
    $('camp-cur-seed').textContent = r?.result?.seed_code || code;
  }
});

function log(text, cls = 'sys') {
  const el = document.createElement('div');
  el.className = cls;
  el.textContent = text;
  $('log').appendChild(el);
  $('log').scrollTop = $('log').scrollHeight;
  return el;
}

function formatUsage(usage) {
  if (!usage) return '';
  const inp = Number(usage.input_tokens || 0);
  const out = Number(usage.output_tokens || 0);
  const total = Number(usage.total_tokens ?? (inp + out));
  if (total <= 0 && inp <= 0 && out <= 0) return '';
  return `Tokens: ${fmt(inp)} in / ${fmt(out)} out (${fmt(total)} total)`;
}

function syncClockFromResponse(r) {
  if (r && typeof r.sim_time_s === 'number' && Number.isFinite(r.sim_time_s)) {
    S.simTime = r.sim_time_s;
    if ($('clock')) $('clock').textContent = clock(r.sim_time_s);
  }
}

async function command(text) {
  log(`> ${text}`, 'you');
  try {
    const r = await post('/api/command', { text });
    syncClockFromResponse(r);
    if (r.reply) log(r.reply);
    if (text.trim().toLowerCase() === 'confirm' && r.ok !== false && SINGLE_BUILD_TOOLS.has(S.tool)) {
      const builtTool = S.tool;
      setTool('orbit');
      if (
        $('chk-autoroute-on-build')?.checked &&
        ['pit', 'dump', 'stockpile', 'paf_dump', 'topsoil'].includes(builtTool)
      ) {
        await pollNow();
        const rdNow = S.lastReadiness || {};
        if (rdNow.has_pit && (S.lastLayout?.dumps?.length || 0) > 0) {
          await callTool('propose_auto_roads', {});
        }
      }
    }
    if (r.reset) await loadFull();
    else await pollNow();
    return r;
  } catch (e) {
    log(`Error: ${e.message}`);
    return { ok: false, reply: e.message };
  }
}

async function callTool(name, args = {}) {
  try {
    const r = await post('/api/tool', { name, args });
    syncClockFromResponse(r);
    if (r.reply) log(r.reply);
    if (r.reset) await loadFull();
    else await pollNow();
    return r;
  } catch (e) {
    log(`Error: ${e.message}`);
    return { ok: false, reply: e.message };
  }
}

async function say(text) {
  log(`> ${text}`, 'you');
  const thinking = log('thinking…', 'thinking');
  try {
    const r = await post('/api/say', { text });
    thinking.remove();
    syncClockFromResponse(r);
    const isAgent = r.source === 'agent';
    if (isAgent && Array.isArray(r.tool_calls) && r.tool_calls.length) {
      for (const tc of r.tool_calls) {
        const argPairs = Object.entries(tc.input || {})
          .map(([k, v]) => `${k}=${typeof v === 'object' ? JSON.stringify(v) : v}`)
          .join(', ');
        const okMark = tc.result && tc.result.ok === false ? '✗' : '✓';
        log(`↳ ${tc.name}(${argPairs}) ${okMark}`, 'tool-trace');
      }
    }
    if (r.reply) log(r.reply, isAgent ? 'agent' : 'sys');
    if (isAgent) {
      const usageLine = formatUsage(r.usage);
      if (usageLine) log(usageLine, 'usage');
    }
    if (text.trim().toLowerCase() === 'confirm' && r.ok !== false && SINGLE_BUILD_TOOLS.has(S.tool)) {
      const builtTool = S.tool;
      setTool('orbit');
      if (
        $('chk-autoroute-on-build')?.checked &&
        ['pit', 'dump', 'stockpile', 'paf_dump', 'topsoil'].includes(builtTool)
      ) {
        await pollNow();
        const rdNow = S.lastReadiness || {};
        if (rdNow.has_pit && (S.lastLayout?.dumps?.length || 0) > 0) {
          await callTool('propose_auto_roads', {});
        }
      }
    }
    if (r.reset) await loadFull();
    else await pollNow();
  } catch (e) {
    thinking.remove();
    log(`Error: ${e.message}`);
  }
}

$('cmd-form').addEventListener('submit', (e) => {
  e.preventDefault();
  const text = $('cmd').value.trim();
  if (text) say(text);
  $('cmd').value = '';
});
for (const chip of document.querySelectorAll('.tutor-chip')) {
  chip.addEventListener('click', async () => {
    const topic = chip.dataset.tutor || 'bottlenecks';
    const labelTxt = chip.textContent?.trim() || topic;
    log(`> [AI Tutor] ${labelTxt}`, 'you');
    try {
      const r = await post('/api/tool', { name: 'engineering_tutor', args: { topic } });
      if (r && (r.reply || r.message)) log(r.reply || r.message, 'agent');
      await pollNow();
    } catch (e) {
      log(`Tutor error: ${e.message}`);
    }
  });
}
$('btn-mg-hint')?.addEventListener('click', async () => {
  const topic = $('mission-guide')?.dataset.topic || 'expansion';
  log(`> [Mission Tutor Hint] (${topic})`, 'you');
  try {
    const r = await post('/api/tool', { name: 'engineering_tutor', args: { topic } });
    if (r && (r.reply || r.message)) log(r.reply || r.message, 'agent');
    await pollNow();
  } catch (e) {
    log(`Tutor error: ${e.message}`);
  }
});
for (const btn of document.querySelectorAll('.scenario-btn')) {
  btn.addEventListener('click', async () => {
    const sid = btn.dataset.scenario;
    if (!sid) return;
    closeAllMenus();
    log(`> Loading starter scenario: ${sid}…`, 'you');
    const r = await callTool('load_scenario', { scenario_id: sid });
    if (r && r.ok !== false) await loadFull();
  });
}
for (const btn of document.querySelectorAll('.ws-preset-btn')) {
  btn.addEventListener('click', () => {
    const p = btn.dataset.wsPreset;
    closeAllMenus();
    if (p === 'build') {
      setPanelCollapsed($('toolbar'), false);
      setPanelCollapsed($('stats'), false);
      setPanelCollapsed($('console'), false);
      setSubsurfaceOpen(false);
      document.body.classList.add('hide-labels');
      if ($('chk-labels')) $('chk-labels').checked = false;
      callTool('control_camera', { preset: 'overview' });
    } else if (p === 'watch') {
      setPanelCollapsed($('toolbar'), true);
      setPanelCollapsed($('console'), true);
      setPanelCollapsed($('stats'), false);
      setSubsurfaceOpen(false);
      document.body.classList.remove('hide-labels');
      if ($('chk-labels')) $('chk-labels').checked = true;
      callTool('control_camera', { preset: 'overview' });
    } else if (p === 'water') {
      setPanelCollapsed($('toolbar'), false);
      setPanelCollapsed($('stats'), false);
      setPanelCollapsed($('console'), true);
      setSubsurfaceOpen(false);
      document.body.classList.remove('hide-labels');
      if ($('chk-labels')) $('chk-labels').checked = true;
      const sb = $('stats');
      if (sb) sb.scrollTop = Math.round(sb.scrollHeight * 0.72);
      openWaterDiagram(true);
      callTool('control_camera', { target: 'pond', zoom: 'medium' });
    } else if (p === 'geology') {
      setPanelCollapsed($('toolbar'), true);
      setPanelCollapsed($('console'), true);
      setSubsurfaceOpen(true);
    }
    log(`Workspace preset: ${btn.textContent?.trim() || p}.`, 'sys');
  });
}
function highlightSequenceButton(btnId) {
  const el = $(btnId);
  if (!el) return;
  const stats = el.closest('#stats');
  if (stats) setPanelCollapsed(stats, false);
  const det = el.closest('details');
  if (det) det.open = true;
  el.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  el.classList.remove('btn-pulse');
  void el.offsetWidth;
  el.classList.add('btn-pulse');
  el.focus();
}

function setPlayButtonState(isRunning) {
  S.running = Boolean(isRunning);
  const btn = $('btn-play');
  if (btn) {
    btn.textContent = S.running ? '⏸ Pause' : '▶ Start';
    btn.classList.toggle('running', S.running);
  }
}

$('btn-play').addEventListener('click', async () => {
  const starting = !S.running;
  if (starting && !S.assigned) {
    setTool('assign');
    log('No excavator/trucks assigned yet. Click Assign in the Assign & Cutoff panel (all built destinations are pre-selected), then click Start.');
    return;
  }
  if (starting) {
    const rd = S.lastReadiness || {};
    const pitDug = Number(S.lastStats?.pit_removed_bank_m3 ?? 0);
    const blastedNow = Number(S.lastStats?.blasted_in_place_m3 ?? 0);
    if (rd.has_pit && !rd.topsoil_stripped && !rd.topsoil_stripping && pitDug <= 0) {
      highlightSequenceButton('btn-strip-topsoil');
      log('Safe startup (Step 1/3): Pit topsoil is still intact. Click "Strip Topsoil" in the top Operations bar (bulldozers, loader & trucks strip 0.5 m topsoil with 0 kg explosives), then "Free-Dig OB".');
      return;
    }
    if (rd.has_pit && !rd.topsoil_stripping && !rd.overburden_ready && blastedNow <= 0 && pitDug <= 0) {
      highlightSequenceButton('btn-strip-ob');
      log('Safe startup (Step 2/3): Release Bench 1 unconsolidated overburden first. Click "Free-Dig OB" in the top Operations bar (0 kg explosives — mechanical free-dig, no blasting under trucks), then click Start.');
      return;
    }
  }
  // Flip Start <-> Pause immediately for crisp visual feedback, then sync with server
  setPlayButtonState(starting);
  const r = await command(starting ? 'start' : 'pause');
  if (r && r.ok === false) {
    setPlayButtonState(!starting);
  }
});
$('btn-restart-sim')?.addEventListener('click', async () => {
  setPlayButtonState(false);
  await callTool('restart_simulation', {});
});
$('btn-reset-blank')?.addEventListener('click', async () => {
  const hasBuilt = Boolean(
    (S.lastLayout?.pits?.length || 0) +
    (S.lastLayout?.dumps?.length || 0) +
    (S.lastLayout?.plants?.length || 0) +
    (S.lastLayout?.tsfs?.length || 0) > 0
  );
  if (hasBuilt && !window.confirm(
    'Clear all built mine components and start over from a blank slate?\n\nTip: Click "Restart Sim" instead if you want to keep your built mine and only rewind time to Day 1.'
  )) {
    return;
  }
  setPlayButtonState(false);
  await command('reset');
});
$('sel-speed').addEventListener('change', (e) => command(`speed ${e.target.value}`));
let skipBusy = false;
$('sel-skip')?.addEventListener('change', async (e) => {
  const sel = e.target;
  const spec = sel.value;
  if (!spec || skipBusy) {
    sel.value = '';
    return;
  }
  skipBusy = true;
  sel.disabled = true;
  try {
    await command(`advance ${spec}`);
  } finally {
    skipBusy = false;
    sel.disabled = false;
    sel.value = '';
  }
});
$('sel-deposit')?.addEventListener('change', (e) => command(`deposit ${e.target.value}`));
$('sel-terrain')?.addEventListener('change', (e) => command(e.target.value === 'sample' ? 'dem sample' : 'dem flat'));
$('btn-drill').addEventListener('click', () => command('drill'));
$('chk-drillholes')?.addEventListener('change', (e) => {
  const on = Boolean(e.target.checked);
  S.showDrillholes = on;
  S.drillholesKey = '';
  updateDrillholes(S.lastLayout?.drillholes || []);
  callTool('set_display', { show_drillholes: on });
});
$('chk-dh-labels')?.addEventListener('change', (e) => {
  const on = Boolean(e.target.checked);
  document.body.classList.toggle('hide-dh-labels', !on);
  callTool('set_display', { show_drillhole_labels: on });
});
$('chk-labels')?.addEventListener('change', (e) => {
  const on = Boolean(e.target.checked);
  document.body.classList.toggle('hide-labels', !on);
  callTool('set_display', { show_labels: on });
});
$('btn-corelog')?.addEventListener('click', () => setCoreLogOpen(!S.coreLogOpen));
$('btn-corelog-close')?.addEventListener('click', () => setCoreLogOpen(false));
$('sel-core-hole')?.addEventListener('change', (e) => {
  S.selectedHoleId = Number(e.target.value) || null;
  renderCoreLog();
});
$('btn-core-open-3d')?.addEventListener('click', () => setSubsurfaceOpen(true));
$('btn-subsurface')?.addEventListener('click', () => setSubsurfaceOpen(!S.sub.open));
$('btn-sub-close')?.addEventListener('click', () => setSubsurfaceOpen(false));
$('chk-sub-spoiler')?.addEventListener('change', (e) => {
  S.sub.source = e.target.checked ? 'true' : 'drilled';
  fetchSubsurfaceOrebody({ preserveCutoff: true });
});
$('sel-sub-mode')?.addEventListener('change', (e) => {
  S.sub.mode = e.target.value;
  rebuildSubsurfaceMeshes();
});
$('sel-sub-color')?.addEventListener('change', (e) => {
  S.sub.colorBy = e.target.value;
  rebuildSubsurfaceMeshes();
});
$('rng-sub-cutoff')?.addEventListener('input', (e) => {
  S.sub.cutoff = Number(e.target.value);
  const d = S.sub.data;
  const dec = d && d.primary_element === 'Fe' ? 1 : 2;
  const unit = d ? d.unit : S.gradeUnit;
  if ($('val-sub-cutoff')) $('val-sub-cutoff').textContent = `${S.sub.cutoff.toFixed(dec)} ${unit}`;
  rebuildSubsurfaceMeshes();
});
$('rng-sub-opacity')?.addEventListener('input', (e) => {
  S.sub.groundOpacity = Number(e.target.value);
  if ($('val-sub-opacity')) $('val-sub-opacity').textContent = `${Math.round(S.sub.groundOpacity * 100)}%`;
  applyTerrainSubsurfaceStyle();
});
$('rng-sub-slice-x')?.addEventListener('input', (e) => {
  S.sub.sliceX = Number(e.target.value);
  if ($('val-sub-sx')) $('val-sub-sx').textContent = `${S.sub.sliceX} m`;
  updateSubsurfaceClipPlanes();
});
$('rng-sub-slice-y')?.addEventListener('input', (e) => {
  S.sub.sliceY = Number(e.target.value);
  if ($('val-sub-sy')) $('val-sub-sy').textContent = `${S.sub.sliceY} m`;
  updateSubsurfaceClipPlanes();
});
$('rng-sub-slice-z')?.addEventListener('input', (e) => {
  S.sub.sliceZ = Number(e.target.value);
  if ($('val-sub-sz')) $('val-sub-sz').textContent = `${S.sub.sliceZ} m`;
  updateSubsurfaceClipPlanes();
});
$('chk-sub-traces')?.addEventListener('change', (e) => {
  S.sub.showTraces = Boolean(e.target.checked);
  rebuildSubsurfaceMeshes();
});
$('chk-sub-wire')?.addEventListener('change', (e) => {
  S.sub.wireframe = Boolean(e.target.checked);
  applyTerrainSubsurfaceStyle();
});
$('chk-sub-mined')?.addEventListener('change', (e) => {
  S.sub.includeMined = Boolean(e.target.checked);
  fetchSubsurfaceOrebody({ preserveCutoff: true });
});
$('btn-sub-refresh')?.addEventListener('click', () => fetchSubsurfaceOrebody({ preserveCutoff: true }));
$('btn-sub-reset')?.addEventListener('click', () => {
  const d = S.sub.data;
  S.sub.sliceX = d ? d.width_m : 500;
  S.sub.sliceY = d ? d.length_m : 400;
  S.sub.sliceZ = 0;
  if ($('rng-sub-slice-x')) $('rng-sub-slice-x').value = String(S.sub.sliceX);
  if ($('rng-sub-slice-y')) $('rng-sub-slice-y').value = String(S.sub.sliceY);
  if ($('rng-sub-slice-z')) $('rng-sub-slice-z').value = '0';
  if ($('val-sub-sx')) $('val-sub-sx').textContent = `${S.sub.sliceX} m`;
  if ($('val-sub-sy')) $('val-sub-sy').textContent = `${S.sub.sliceY} m`;
  if ($('val-sub-sz')) $('val-sub-sz').textContent = '0 m';
  updateSubsurfaceClipPlanes();
});
$('btn-blast').addEventListener('click', () => {
  const pits = S.lastLayout?.pits || [];
  if (pits.length === 1 && !pits[0].topsoil_stripped) {
    callTool('blast', { pit_id: pits[0].id, require_prestrip: true });
  } else {
    command('blast');
  }
});
$('btn-strip-topsoil')?.addEventListener('click', async () => {
  const r = await callTool('strip_topsoil', { simulated: true });
  if (r && r.ok !== false) {
    setPlayButtonState(true);
  }
});
$('btn-strip-ob')?.addEventListener('click', async () => {
  const r = await callTool('strip_overburden', {});
  if (r && r.ok !== false) {
    log('Ready (Step 3/3): Bench 1 overburden released for mechanical free-digging (0 kg explosives). Click Start to begin safe haulage!');
  }
});
$('chk-autoblast').addEventListener('change', async (e) => {
  autoBlastPending = true;
  try {
    await command(e.target.checked ? 'autoblast on' : 'autoblast off');
  } finally {
    autoBlastPending = false;
  }
});
$('chk-dewater')?.addEventListener('change', async (e) => {
  dewaterPending = true;
  try {
    await command(e.target.checked ? 'dewater on' : 'dewater off');
  } finally {
    dewaterPending = false;
  }
});
$('chk-ard-treat')?.addEventListener('change', async (e) => {
  ardTreatPending = true;
  try {
    await command(e.target.checked ? 'ard treat on' : 'ard treat off');
  } finally {
    ardTreatPending = false;
  }
});
$('chk-zero-discharge')?.addEventListener('change', async (e) => {
  zeroDischargePending = true;
  try {
    await callTool('set_climate', { zero_discharge: Boolean(e.target.checked) });
  } finally {
    zeroDischargePending = false;
  }
});
const CLIMATE_PRESETS = {
  arid: { rain: 0.5, evap: 7.0 },
  semiarid: { rain: 1.5, evap: 5.0 },
  temperate: { rain: 3.5, evap: 3.0 },
  monsoon: { rain: 12.0, evap: 3.5 },
  storm: { rain: 45.0, evap: 2.0 },
};
$('sel-climate')?.addEventListener('change', async (e) => {
  const p = CLIMATE_PRESETS[e.target.value];
  if (!p) return;
  if ($('inp-rain')) $('inp-rain').value = String(p.rain);
  if ($('inp-evap')) $('inp-evap').value = String(p.evap);
  await callTool('set_climate', { rainfall_mm_day: p.rain, evaporation_mm_day: p.evap });
});
$('btn-climate-set')?.addEventListener('click', async () => {
  const rain = Math.max(0, Number($('inp-rain')?.value ?? 1.5));
  const evap = Math.max(0, Number($('inp-evap')?.value ?? 5.0));
  await callTool('set_climate', { rainfall_mm_day: rain, evaporation_mm_day: evap });
});

// Phase 13A: Interactive GoldSim-Style Water Balance Flow Diagram & Seasonal Hydrograph
function openWaterDiagram(show = true) {
  const panel = $('water-diagram-panel');
  if (!panel) return;
  panel.hidden = !show;
  if (show) {
    positionPanelBelowFeedback(panel);
    if (S.lastWaterNetwork) renderWaterBalanceDiagram(S.lastWaterNetwork);
  }
}

function renderWaterBalanceDiagram(wn) {
  if (!wn) return;
  const clim = wn.climate || {};
  const tot = wn.totals || {};
  const nodes = wn.nodes || [];
  const links = wn.links || [];
  const linkById = Object.fromEntries(links.map((l) => [l.id, l]));

  const selProf = $('sel-wb-profile');
  if (selProf && document.activeElement !== selProf && clim.profile) {
    selProf.value = clim.profile;
  }
  const climBadge = $('wb-clim-badge');
  if (climBadge) {
    climBadge.classList.toggle('storm', Boolean(clim.storm_active));
    climBadge.textContent = clim.storm_active
      ? `⛈ STORM ${Number(clim.eff_rain_mm_day ?? 0).toFixed(0)} mm/d (${clim.storm_remaining_h} h left)`
      : `Rain ${Number(clim.eff_rain_mm_day ?? 0).toFixed(1)} · Evap ${Number(clim.eff_evap_mm_day ?? 0).toFixed(1)} mm/d`;
  }
  const errBadge = $('wb-err-badge');
  if (errBadge) {
    const err = Number(tot.water_balance_error_m3 ?? 0);
    errBadge.textContent = `Closure Δ = ${Math.abs(err) < 1e-4 ? '0.0' : err.toExponential(1)} m³`;
  }
  if ($('wb-day-badge')) {
    const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    const mName = months[Number(clim.month_index ?? 0) % 12];
    $('wb-day-badge').textContent = `Day ${Math.floor(Number(clim.day_of_year ?? 0)) + 1} (${mName}) · ${clim.label || 'Steady'}`;
  }

  const isLight = window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches;
  const fg = isLight ? '#0f172a' : '#e2e8f0';
  const muted = isLight ? '#475569' : '#94a3b8';
  const cardBg = isLight ? '#ffffff' : '#111827';
  const boundaryBg = isLight ? '#e2e8f0' : '#1e293b';
  const statusStroke = (st) => (st === 'crit' ? '#ef4444' : (st === 'warn' ? '#f59e0b' : '#0284c7'));

  const pitNode = nodes.find((n) => n.kind === 'pit');
  const pondNodes = nodes.filter((n) => n.kind === 'water_pond');
  const tsfNode = nodes.find((n) => n.kind === 'tsf');
  const plantNode = nodes.find((n) => n.kind === 'plant');

  const pondStorage = pondNodes.reduce((a, n) => a + Number(n.storage_m3 || 0), 0);
  const pondCap = pondNodes.reduce((a, n) => a + Number(n.capacity_m3 || 0), 0);
  const pondOverflow = pondNodes.reduce((a, n) => a + Number(n.overflow_m3 || 0), 0);
  const pondOvRate = pondNodes.reduce((a, n) => a + Number(n.last_overflow_m3_day || 0), 0);
  const pondPct = pondCap > 0 ? Math.min(100, (pondStorage / pondCap) * 100) : 0;
  const pondStatus = pondNodes.some((n) => n.status === 'crit') ? 'crit' : (pondNodes.some((n) => n.status === 'warn') ? 'warn' : 'ok');
  const firstPond = pondNodes[0];
  const pondSubTxt = !pondNodes.length
    ? 'No ponds built'
    : (pondOvRate > 0.5
      ? `OVERFLOW +${fmt(pondOvRate, 0)} m³/d`
      : (pondOverflow > 1
        ? `Cap ${fmt(pondCap)} · Ov ${fmt(pondOverflow, 0)} m³`
        : `Cap ${fmt(pondCap)} m³ (${pondPct.toFixed(0)}%)`));

  const rateLbl = (id) => {
    const l = linkById[id];
    if (!l) return '0 m³/d';
    const r = Number(l.flow_m3_day || 0);
    return r >= 1000 ? `${(r / 1000).toFixed(1)}k m³/d` : `${Math.round(r)} m³/d`;
  };
  const shortRate = (id) => {
    const l = linkById[id];
    if (!l) return '0';
    const r = Number(l.flow_m3_day || 0);
    return r >= 1000 ? `${(r / 1000).toFixed(1)}k` : `${Math.round(r)}`;
  };
  const strokeW = (id) => {
    const r = Number(linkById[id]?.flow_m3_day || 0);
    return Math.max(1.6, Math.min(4.2, 1.6 + Math.log10(1 + r) * 0.72));
  };

  const drawStorageBox = (x, y, w, h, title, mainTxt, subTxt, pct, status, targetKey) => {
    const fillW = Math.round(((w - 16) * Math.max(0, Math.min(100, pct))) / 100);
    const barCol = status === 'crit' ? '#ef4444' : (status === 'warn' ? '#d97706' : '#0284c7');
    return `
      <g class="wb-node" ${targetKey ? `data-wb-target="${targetKey}"` : ''}>
        <rect class="wb-box" x="${x}" y="${y}" width="${w}" height="${h}" rx="7" fill="${cardBg}" stroke="${statusStroke(status)}" stroke-width="2" />
        <text x="${x + 8}" y="${y + 17}" font-size="11" font-weight="700" fill="${fg}">${title}</text>
        <text x="${x + 8}" y="${y + 35}" font-size="12.5" font-weight="700" fill="${barCol}">${mainTxt}</text>
        <text x="${x + 8}" y="${y + 50}" font-size="9.5" fill="${muted}">${subTxt}</text>
        <rect x="${x + 8}" y="${y + h - 15}" width="${w - 16}" height="7" rx="3" fill="${boundaryBg}" />
        <rect x="${x + 8}" y="${y + h - 15}" width="${fillW}" height="7" rx="3" fill="${barCol}" />
      </g>`;
  };

  const drawBoundary = (x, y, w, h, title, val, col) => `
    <g>
      <rect x="${x}" y="${y}" width="${w}" height="${h}" rx="6" fill="${boundaryBg}" stroke="${col}" stroke-width="1.3" />
      <text x="${x + w / 2}" y="${y + 15}" text-anchor="middle" font-size="10" font-weight="700" fill="${fg}">${title}</text>
      <text x="${x + w / 2}" y="${y + 29}" text-anchor="middle" font-size="9.5" font-weight="600" fill="${col}">${val}</text>
    </g>`;

  // 4 balanced columns inside 760-px viewBox with generous 52-px inter-node flow channels (zero label collisions!)
  // Cols: x=14 (w=146 -> 160), x=212 (w=146 -> 358), x=410 (w=146 -> 556), x=608 (w=138 -> 746)
  const cBlue = isLight ? '#0369a1' : '#38bdf8';
  const cAmb = isLight ? '#b45309' : '#f59e0b';
  const cGrn = isLight ? '#047857' : '#10b981';

  const svg = $('wb-svg');
  if (svg) {
    svg.innerHTML = `
      <defs>
        <marker id="arr-blue" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="9" markerHeight="9" markerUnits="userSpaceOnUse" orient="auto-start-reverse">
          <path d="M0,1 L9,5 L0,9 z" fill="${cBlue}" />
        </marker>
        <marker id="arr-amb" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="9" markerHeight="9" markerUnits="userSpaceOnUse" orient="auto-start-reverse">
          <path d="M0,1 L9,5 L0,9 z" fill="${cAmb}" />
        </marker>
        <marker id="arr-grn" viewBox="0 0 10 10" refX="8" refY="5" markerWidth="9" markerHeight="9" markerUnits="userSpaceOnUse" orient="auto-start-reverse">
          <path d="M0,1 L9,5 L0,9 z" fill="${cGrn}" />
        </marker>
      </defs>
      <!-- Top Inflow Boundary Nodes -->
      ${drawBoundary(14, 10, 146, 38, 'Groundwater', `${rateLbl('gw')} · ${fmt(linkById.gw?.cumulative_m3 ?? 0)} m³`, cBlue)}
      ${drawBoundary(212, 10, 146, 38, 'Rainfall + Runoff', `${rateLbl('rain')} / ${rateLbl('runoff')}`, cBlue)}
      ${drawBoundary(410, 10, 146, 38, 'Direct Rain (TSF)', `${fmt(tot.inflows_m3 ?? 0)} m³ total in`, cBlue)}
      ${drawBoundary(608, 10, 138, 38, 'Fresh Make-up', `${rateLbl('makeup')} · ${fmt(linkById.makeup?.cumulative_m3 ?? 0)} m³`, cGrn)}

      <!-- Inflow Arrows -->
      <line x1="87" y1="48" x2="87" y2="95" stroke="${cBlue}" stroke-width="${strokeW('gw')}" marker-end="url(#arr-blue)" />
      <line x1="285" y1="48" x2="285" y2="95" stroke="${cBlue}" stroke-width="${strokeW('runoff')}" marker-end="url(#arr-blue)" />
      <line x1="483" y1="48" x2="483" y2="95" stroke="${cBlue}" stroke-width="${strokeW('rain')}" marker-end="url(#arr-blue)" />
      <line x1="677" y1="48" x2="677" y2="95" stroke="${cGrn}" stroke-width="${strokeW('makeup')}" marker-end="url(#arr-grn)" />

      <!-- Core Storage & Process Nodes (click any node to inspect in 3D!) -->
      ${drawStorageBox(14, 100, 146, 82, pitNode ? pitNode.label : 'Pit Sump', pitNode ? `${fmt(pitNode.storage_m3)} m³` : 'No pit', pitNode ? `Depth ${pitNode.depth_m.toFixed(2)} m · Dewat ${pitNode.setpoint_status.toUpperCase()}` : 'Build pit', pitNode ? pitNode.fill_pct : 0, pitNode ? pitNode.status : 'ok', pitNode ? pitNode.id : '')}
      ${drawStorageBox(212, 100, 146, 82, `Water Ponds (${pondNodes.length})`, `${fmt(pondStorage)} m³`, pondSubTxt, pondPct, pondStatus, firstPond ? firstPond.id : '')}
      ${drawStorageBox(410, 100, 146, 82, tsfNode ? tsfNode.label : 'TSF Pond', tsfNode ? `${fmt(tsfNode.storage_m3)} m³` : 'No TSF', tsfNode ? `Freeboard ${tsfNode.freeboard_m.toFixed(2)} m` : 'Build TSF', tsfNode ? tsfNode.fill_pct : 0, tsfNode ? tsfNode.status : 'ok', tsfNode ? tsfNode.id : '')}
      ${drawStorageBox(608, 100, 138, 82, plantNode ? `Plant ${plantNode.target_id}` : 'Processing Plant', plantNode ? plantNode.setpoint_status.replace(/_/g, ' ') : 'none', `Slurry ${rateLbl('slurry')}`, plantNode && plantNode.status === 'ok' ? 100 : 35, plantNode ? plantNode.status : 'ok', plantNode ? plantNode.id : '')}

      <!-- Internal Transfer Arrows (generous 52-px channels, crisp centered labels) -->
      <line x1="162" y1="141" x2="207" y2="141" stroke="${cBlue}" stroke-width="${strokeW('dewater')}" marker-end="url(#arr-blue)" />
      <text x="186" y="131" text-anchor="middle" font-size="8.5" font-weight="600" fill="${cBlue}">Dewat</text>
      <text x="186" y="156" text-anchor="middle" font-size="8" fill="${muted}">${shortRate('dewater')}</text>

      <line x1="360" y1="141" x2="405" y2="141" stroke="${cBlue}" stroke-width="${strokeW('dewater')}" marker-end="url(#arr-blue)" />
      <text x="384" y="131" text-anchor="middle" font-size="8.5" font-weight="600" fill="${muted}">Transfer</text>

      <line x1="606" y1="125" x2="561" y2="125" stroke="${cAmb}" stroke-width="${strokeW('slurry')}" marker-end="url(#arr-amb)" />
      <text x="582" y="116" text-anchor="middle" font-size="8.5" font-weight="700" fill="${cAmb}">Slurry</text>
      <line x1="558" y1="160" x2="603" y2="160" stroke="${cGrn}" stroke-width="${strokeW('reclaim')}" marker-end="url(#arr-grn)" />
      <text x="582" y="175" text-anchor="middle" font-size="8.5" font-weight="700" fill="${cGrn}">Reclaim</text>

      <!-- Outflow Arrows -->
      <line x1="87" y1="182" x2="87" y2="225" stroke="${cGrn}" stroke-width="${strokeW('river')}" marker-end="url(#arr-grn)" />
      <line x1="285" y1="182" x2="285" y2="225" stroke="${cAmb}" stroke-width="${strokeW('evap')}" marker-end="url(#arr-amb)" />
      <line x1="454" y1="182" x2="454" y2="225" stroke="${cAmb}" stroke-width="${strokeW('seepage')}" marker-end="url(#arr-amb)" />
      <line x1="512" y1="182" x2="512" y2="225" stroke="${cAmb}" stroke-width="${strokeW('entrained')}" marker-end="url(#arr-amb)" />

      <!-- Bottom Outflow Boundary Nodes -->
      ${drawBoundary(14, 230, 146, 40, tot.zero_discharge ? 'Zero Discharge' : 'River Discharge', `${fmt(linkById.river?.cumulative_m3 ?? 0)} m³ out`, cGrn)}
      ${drawBoundary(212, 230, 146, 40, 'Evaporation Loss', `${rateLbl('evap')} · ${fmt(linkById.evap?.cumulative_m3 ?? 0)} m³`, cAmb)}
      ${drawBoundary(410, 230, 146, 40, 'Seepage + Entrained', `${fmt((linkById.seepage?.cumulative_m3 ?? 0) + (linkById.entrained?.cumulative_m3 ?? 0))} m³`, cAmb)}
      ${drawBoundary(608, 230, 138, 40, 'Site Storage Total', `${fmt(tot.storage_m3 ?? 0)} m³ stored`, cBlue)}
    `;
    svg.querySelectorAll('[data-wb-target]').forEach((el) => {
      el.addEventListener('click', () => {
        const tgt = el.getAttribute('data-wb-target');
        if (tgt) callTool('control_camera', { target: tgt, zoom: 'medium', inspect: true });
      });
    });
  }

  // 365-Day Seasonal Hydrograph SVG (with explicit mm/d axis & live storm surge spike marker)
  const hsvg = $('wb-hydro-svg');
  if (hsvg) {
    const mr = Array.isArray(clim.monthly_rain) && clim.monthly_rain.length === 12 ? clim.monthly_rain : Array(12).fill(2.5);
    const me = Array.isArray(clim.monthly_evap) && clim.monthly_evap.length === 12 ? clim.monthly_evap : Array(12).fill(4.5);
    const yMax = Math.max(10, ...mr, ...me) * 1.15;
    const x0 = 42, x1 = 744, yTop = 10, yBot = 60;
    const px = (i) => x0 + ((i + 0.5) / 12) * (x1 - x0);
    const py = (v) => yBot - (Math.max(0, v) / yMax) * (yBot - yTop);
    const rainPts = mr.map((v, i) => `${px(i).toFixed(1)},${py(v).toFixed(1)}`).join(' ');
    const evapPts = me.map((v, i) => `${px(i).toFixed(1)},${py(v).toFixed(1)}`).join(' ');
    const dayX = x0 + ((Number(clim.day_of_year ?? 0) % 365) / 365) * (x1 - x0);
    const mLbls = ['J', 'F', 'M', 'A', 'M', 'J', 'J', 'A', 'S', 'O', 'N', 'D'];
    const labelsSvg = mLbls.map((m, i) => `<text x="${px(i).toFixed(1)}" y="74" text-anchor="middle" font-size="9.5" fill="${muted}">${m}</text>`).join('');
    const stormSpike = clim.storm_active
      ? `<line x1="${dayX.toFixed(1)}" y1="${yTop - 3}" x2="${dayX.toFixed(1)}" y2="${yBot}" stroke="#ef4444" stroke-width="2.6" />
         <circle cx="${dayX.toFixed(1)}" cy="${yTop + 2}" r="3.5" fill="#ef4444" />
         <text x="${Math.min(x1 - 120, dayX + 8).toFixed(1)}" y="${yTop + 6}" font-size="9" font-weight="700" fill="#ef4444">⛈ Storm ${Number(clim.eff_rain_mm_day ?? 0).toFixed(0)} mm/d</text>`
      : `<line x1="${dayX.toFixed(1)}" y1="${yTop - 2}" x2="${dayX.toFixed(1)}" y2="${yBot}" stroke="${cGrn}" stroke-width="2" />`;
    hsvg.innerHTML = `
      <line x1="${x0}" y1="${yBot}" x2="${x1}" y2="${yBot}" stroke="${muted}" stroke-opacity="0.35" />
      <text x="4" y="16" font-size="8.5" fill="${muted}">${yMax.toFixed(0)} mm/d</text>
      <text x="20" y="${yBot}" font-size="8.5" fill="${muted}">0</text>
      <polyline fill="none" stroke="${cBlue}" stroke-width="2.2" points="${rainPts}" />
      <polyline fill="none" stroke="${cAmb}" stroke-width="2" stroke-dasharray="4 2" points="${evapPts}" />
      ${stormSpike}
      ${labelsSvg}
      <text x="612" y="16" font-size="9.5" font-weight="600" fill="${cBlue}">▬ Rain</text>
      <text x="670" y="16" font-size="9.5" font-weight="600" fill="${cAmb}">╌ Evap</text>
    `;
  }
}

$('menu-water-diagram')?.addEventListener('click', () => { closeAllMenus(); openWaterDiagram(true); });
$('btn-open-wb-diagram')?.addEventListener('click', () => openWaterDiagram(true));
$('btn-wb-close')?.addEventListener('click', () => openWaterDiagram(false));
$('fp-wat-main')?.closest('.fp-card')?.addEventListener('click', () => openWaterDiagram(true));
$('sel-wb-profile')?.addEventListener('change', async (e) => {
  await callTool('set_climate_profile', { profile: e.target.value });
});
const triggerStormClick = () => callTool('trigger_storm_event', { depth_mm: 120.0, duration_hours: 24.0 });
$('btn-wb-storm')?.addEventListener('click', triggerStormClick);
$('btn-dash-storm')?.addEventListener('click', triggerStormClick);
$('btn-reset').addEventListener('click', () => command('reset'));
$('btn-blueprint-mode')?.addEventListener('click', async () => {
  const next = !Boolean(S.lastBlueprint?.mode);
  await callTool('set_blueprint_mode', { enabled: next });
});
$('btn-bp-approve')?.addEventListener('click', async () => {
  await callTool('approve_blueprint', { start_sim: true });
});
$('btn-bp-undo')?.addEventListener('click', async () => {
  await callTool('remove_blueprint_task', {});
});
function renderBlueprintSchedule(bp) {
  const listEl = $('bp-sched-list');
  const sumEl = $('bp-sched-summary');
  const badgeEl = $('bp-sched-badge');
  if (!listEl) return;
  const tasks = Array.isArray(bp?.tasks) ? bp.tasks : [];
  if (badgeEl) badgeEl.textContent = `${Number(bp?.built_tasks || 0)}/${tasks.length} built`;
  if (sumEl) {
    sumEl.textContent = tasks.length
      ? `Est. Total CAPEX $${fmt(bp?.total_capex_usd || 0)} · Spent $${fmt(bp?.spent_capex_usd || 0)} · ${Number(bp?.remaining_hours || 0).toFixed(1)} h remaining (${Number(bp?.unapproved_tasks || 0)} awaiting approval)`
      : 'No tasks staged yet. Use Draw tools in 2D Blueprint Mode to plan facilities at $0 upfront CAPEX.';
  }
  listEl.replaceChildren();
  if (!tasks.length) return;
  const byStage = new Map();
  for (const t of tasks) {
    const st = Number(t.stage || 1);
    if (!byStage.has(st)) byStage.set(st, { name: String(t.stage_name || `Stage ${st}`), items: [] });
    byStage.get(st).items.push(t);
  }
  for (const [, grp] of [...byStage.entries()].sort((a, b) => a[0] - b[0])) {
    const hdr = document.createElement('div');
    hdr.className = 'bp-stage-hdr';
    hdr.textContent = grp.name;
    listEl.appendChild(hdr);
    for (const t of grp.items) {
      const row = document.createElement('div');
      row.className = `bp-task-row ${t.status || 'planned'}`;
      const top = document.createElement('div');
      top.className = 'bp-task-top';
      const lbl = document.createElement('span');
      lbl.className = 'bp-task-label';
      lbl.textContent = String(t.label || t.kind || 'Task');
      const right = document.createElement('span');
      right.style.display = 'flex';
      right.style.alignItems = 'center';
      right.style.gap = '6px';
      const stBadge = document.createElement('span');
      stBadge.className = `wb-badge ${t.status === 'built' ? 'ok' : ''}`;
      const pct = Math.round(Number(t.progress || 0) * 100);
      stBadge.textContent = t.status === 'built'
        ? 'BUILT'
        : (t.status === 'building' ? `BUILDING ${pct}%` : (t.approved ? 'QUEUED' : 'PLANNED'));
      right.appendChild(stBadge);
      if (!t.approved && t.status === 'planned') {
        const rm = document.createElement('button');
        rm.type = 'button';
        rm.className = 'bp-task-rm';
        rm.dataset.removeTaskId = String(t.id);
        rm.title = `Remove ${t.label} from Blueprint`;
        rm.textContent = '×';
        rm.addEventListener('click', async () => {
          rm.disabled = true;
          await callTool('remove_blueprint_task', { task_id: t.id });
        });
        right.appendChild(rm);
      }
      top.append(lbl, right);
      const meta = document.createElement('div');
      meta.className = 'bp-task-meta';
      const crew = document.createElement('span');
      crew.textContent = `${t.equipment_label || 'Civil Crew'} · ${(Number(t.duration_s || 0) / 3600).toFixed(0)} h`;
      const cost = document.createElement('span');
      cost.textContent = `$${fmt(t.capex_usd || 0)}`;
      meta.append(crew, cost);
      const bar = document.createElement('div');
      bar.className = 'bp-task-bar';
      const fill = document.createElement('div');
      fill.style.width = `${pct}%`;
      bar.appendChild(fill);
      row.append(top, meta, bar);
      listEl.appendChild(row);
    }
  }
}
$('btn-bp-schedule')?.addEventListener('click', () => {
  const p = $('bp-schedule-panel');
  if (!p) return;
  p.hidden = !p.hidden;
  if (!p.hidden) {
    positionPanelBelowFeedback(p);
    renderBlueprintSchedule(S.lastBlueprint);
  }
});
$('btn-bp-sched-close')?.addEventListener('click', () => {
  if ($('bp-schedule-panel')) $('bp-schedule-panel').hidden = true;
});
$('btn-bp-exit')?.addEventListener('click', async () => {
  await callTool('set_blueprint_mode', { enabled: false });
});
$('btn-truck-plus')?.addEventListener('click', () => callTool('buy_equipment', { kind: 'truck', count: 1 }));
$('btn-truck-minus')?.addEventListener('click', () => {
  const cur = Number($('s-truck-count')?.textContent || 0);
  callTool('set_fleet', { count: Math.max(0, cur - 1) });
});
$('btn-buy-excavator')?.addEventListener('click', () => callTool('buy_equipment', { kind: 'excavator', count: 1 }));
$('btn-buy-truck')?.addEventListener('click', () => callTool('buy_equipment', { kind: 'truck', count: 1 }));
$('btn-buy-bucket')?.addEventListener('click', () => callTool('buy_upgrade', { kind: 'bucket' }));
$('btn-buy-plant-exp')?.addEventListener('click', () => {
  const firstPl = (S.lastLayout?.plants || [])[0];
  const pid = firstPl ? Number(firstPl.id) : 1;
  callTool('draft_blueprint_expansion', {
    kind: 'plant_expansion',
    target_id: pid,
    add_tpd: 2000,
    approve_now: false,
  });
});
$('btn-budget-set')?.addEventListener('click', async () => {
  const m = Number($('inp-budget-m')?.value ?? 25);
  if (!Number.isFinite(m) || m < 0) return;
  await callTool('set_budget', { amount_usd: Math.round(m * 1e6), add: false });
});
$('btn-invest-5m')?.addEventListener('click', async () => {
  await callTool('set_budget', { amount_usd: 5000000, add: true });
});
// Phase 16 UI controls (Optimal Pit & Cutoff, Queue-Aware Dispatch, Engineer View, Powder Factor)
$('btn-opt-pit')?.addEventListener('click', async () => {
  await callTool('optimize_pit_and_cutoff', { max_depth_m: 35, apply_cutoff: false });
});
$('chk-eng-view')?.addEventListener('change', (e) => {
  const det = $('eng-view-details');
  if (det) det.hidden = !e.target.checked;
});
$('sel-dispatch-mode')?.addEventListener('change', async (e) => {
  await callTool('set_dispatch_mode', { mode: e.target.value });
});
$('btn-pf-set')?.addEventListener('click', async () => {
  const pf = Number($('inp-pf')?.value || 0.25);
  await callTool('set_powder_factor', { powder_factor_kg_t: pf });
});

// Phase 18A: Living Mine News Ticker & Student Decision Modal (100% safe DOM textContent)
let _lastShownEventId = null;
let _lastNewsState = null;

function positionPanelBelowFeedback(panel) {
  if (!panel || panel.hidden) return;
  const fb = $('feedback-strip');
  if (fb && !fb.hidden) {
    const fbRect = fb.getBoundingClientRect();
    const topPx = Math.min(Math.ceil(fbRect.bottom + 8), Math.round(window.innerHeight * 0.42));
    panel.style.top = `${topPx}px`;
    if (window.innerWidth <= 700) {
      panel.style.maxHeight = `${Math.max(220, window.innerHeight - topPx - 12)}px`;
    } else {
      panel.style.maxHeight = '';
    }
  } else {
    panel.style.top = '';
    panel.style.maxHeight = '';
  }
}

function openNewsEventModal(ev) {
  const modal = $('event-modal');
  if (!modal || !ev) return;
  const cat = $('event-cat-badge');
  const h = $('event-headline');
  const why = $('event-why');
  const choices = $('event-choices');
  const note = $('event-status-note');
  if (cat) cat.textContent = String(ev.category || 'market').toUpperCase();
  if (h) h.textContent = String(ev.headline || 'Breaking Mine News');
  if (why) why.textContent = String(ev.why || '');
  if ($('event-opt-a-lbl')) $('event-opt-a-lbl').textContent = String(ev.option_a?.label || 'Option A');
  if ($('event-opt-a-hint')) $('event-opt-a-hint').textContent = String(ev.option_a?.hint || '');
  if ($('event-opt-b-lbl')) $('event-opt-b-lbl').textContent = String(ev.option_b?.label || 'Option B');
  if ($('event-opt-b-hint')) $('event-opt-b-hint').textContent = String(ev.option_b?.hint || '');
  modal.dataset.eventId = String(ev.id || '');
  const answered = ev.chosen === 'a' || ev.chosen === 'b';
  if (choices) choices.hidden = answered;
  if (note) {
    note.hidden = !answered;
    note.textContent = answered ? String(ev.resolution_note || 'Decision applied.') : '';
  }
  modal.hidden = false;
  positionPanelBelowFeedback(modal);
}

function updateNewsTicker(news) {
  _lastNewsState = news || null;
  const el = $('news-ticker');
  const muteBtn = $('btn-event-mute');
  if (muteBtn && news) {
    muteBtn.textContent = news.enabled ? 'Mute News' : 'Resume News';
  }
  if (!el || !news) return;
  const pending = news.pending_event || null;
  const active = Array.isArray(news.active_events) ? news.active_events : [];
  el.classList.remove('breaking', 'active-market', 'active-weather');
  if (pending) {
    el.classList.add('breaking');
    el.textContent = `BREAKING: ${pending.ticker_label} — Decide!`;
    const otherModalOpen = ($('campaign-panel') && !$('campaign-panel').hidden)
      || ($('mentor-panel') && !$('mentor-panel').hidden)
      || ($('bp-schedule-panel') && !$('bp-schedule-panel').hidden)
      || ($('water-diagram-panel') && !$('water-diagram-panel').hidden)
      || ($('map-inspector') && !$('map-inspector').hidden && $('map-inspector').classList.contains('pinned'));
    if (_lastShownEventId !== pending.id && !otherModalOpen) {
      _lastShownEventId = pending.id;
      openNewsEventModal(pending);
    }
  } else if (active.length > 0) {
    const cur = active[active.length - 1];
    el.classList.add(cur.category === 'weather' ? 'active-weather' : 'active-market');
    const rem = Number(cur.remaining_hours || 0);
    const remTxt = rem >= 24 ? `${(rem / 24).toFixed(1)}d` : `${rem.toFixed(0)}h`;
    el.textContent = `LIVE: ${cur.ticker_label} (${remTxt} left)`;
  } else {
    const sp = news.spot_prices || {};
    const au = fmt(sp.gold_usd_oz ?? 2600, 0);
    const cu = fmt(sp.copper_usd_t ?? 9120, 0);
    const fe = fmt(sp.iron_usd_t ?? 110, 0);
    el.textContent = `Au $${au}/oz · Cu $${cu}/t · Fe $${fe}/t`;
  }
}

$('news-ticker')?.addEventListener('click', () => {
  const pending = _lastNewsState?.pending_event;
  const active = _lastNewsState?.active_events || [];
  const target = pending || active[active.length - 1] || (_lastNewsState?.recent_history || []).slice(-1)[0];
  if (target) openNewsEventModal(target);
  else log('Market calm — no active breaking news events yet. Keep operating your mine!', 'agent');
});

$('btn-event-close')?.addEventListener('click', () => {
  const modal = $('event-modal');
  if (modal) modal.hidden = true;
});

$('btn-event-mute')?.addEventListener('click', async () => {
  const nextEnabled = !(_lastNewsState?.enabled ?? true);
  const r = await callTool('set_news_events', { enabled: nextEnabled });
  if (r?.ok) {
    if (!nextEnabled && $('event-modal')) $('event-modal').hidden = true;
    await loadFull();
  }
});

async function submitNewsChoice(choice) {
  const modal = $('event-modal');
  const eid = modal?.dataset?.eventId ? Number(modal.dataset.eventId) : undefined;
  const r = await callTool('respond_market_event', { event_id: eid, choice });
  if (r?.ok) {
    if (modal) modal.hidden = true;
    await loadFull();
  }
}
$('btn-event-opt-a')?.addEventListener('click', () => submitNewsChoice('a'));
$('btn-event-opt-b')?.addEventListener('click', () => submitNewsChoice('b'));

// Phase 17: Friendly AI Blueprint Mentor panel & one-tap engineering fixes (100% safe DOM textContent)
async function openBlueprintMentor() {
  const panel = $('mentor-panel');
  const listEl = $('mentor-findings');
  const sumEl = $('mentor-summary');
  const gradeEl = $('mentor-grade');
  if (!panel || !listEl) return;
  panel.hidden = false;
  positionPanelBelowFeedback(panel);
  if (sumEl) sumEl.textContent = 'Running deterministic engineering checks on your blueprint…';
  listEl.replaceChildren();
  const res = await callTool('review_blueprint', {});
  const data = res?.result || res || {};
  if (gradeEl) {
    gradeEl.textContent = `Grade ${data.grade || 'A'} (${data.score ?? 100}/100)`;
    gradeEl.className = `wb-badge ${Number(data.score ?? 100) >= 88 ? 'ok' : ''}`;
  }
  if (sumEl) sumEl.textContent = String(data.summary || data.message || 'Review complete.');
  const findings = Array.isArray(data.findings) ? data.findings : [];
  if (!findings.length) {
    const okCard = document.createElement('div');
    okCard.className = 'mentor-card';
    okCard.textContent = 'Great engineering! No ore sterilization, storm-pond, TSF, slope, or haul-grade issues found.';
    listEl.appendChild(okCard);
    return;
  }
  for (const f of findings) {
    const card = document.createElement('div');
    card.className = `mentor-card ${f.severity === 'crit' ? 'crit' : (f.severity === 'warn' ? 'warn' : '')}`;
    const hdr = document.createElement('div');
    hdr.className = 'mentor-card-hdr';
    const title = document.createElement('span');
    title.textContent = String(f.title || '');
    const sev = document.createElement('span');
    sev.className = 'wb-badge';
    sev.textContent = String(f.severity || 'tip').toUpperCase();
    hdr.append(title, sev);
    const fact = document.createElement('div');
    fact.className = 'mentor-fact';
    fact.textContent = `Fact: ${String(f.fact || '')}`;
    const why = document.createElement('div');
    why.className = 'mentor-why';
    why.textContent = `Why it matters: ${String(f.why || '')}`;
    card.append(hdr, fact, why);
    if (f.fix_action && f.fix_action.tool) {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = 'mentor-fix-btn';
      btn.dataset.rule = String(f.rule || '');
      btn.textContent = String(f.fix_label || 'Apply Fix');
      btn.addEventListener('click', async () => {
        btn.disabled = true;
        const r = await callTool(f.fix_action.tool, f.fix_action.args || {});
        if (r?.ok && String(f.fix_action.tool).startsWith('propose_')) {
          await callTool('confirm_build', {});
        }
        await openBlueprintMentor();
      });
      card.appendChild(btn);
    }
    listEl.appendChild(card);
  }
}
$('btn-bp-mentor')?.addEventListener('click', openBlueprintMentor);
$('btn-tutor-mentor')?.addEventListener('click', openBlueprintMentor);
$('btn-mentor-refresh')?.addEventListener('click', openBlueprintMentor);
$('btn-mentor-close')?.addEventListener('click', () => {
  if ($('mentor-panel')) $('mentor-panel').hidden = true;
});

// Stage V61: Blueprint Side-by-Side Plan Compare (Plan A vs Plan B)
function renderBlueprintCompare(data) {
  const panel = $('bp-compare-panel');
  const recEl = $('bp-cmp-rec');
  const bodyEl = $('bp-cmp-body');
  const badgeEl = $('bp-cmp-badge');
  if (!panel || !recEl || !bodyEl) return;
  recEl.textContent = data.recommendation || data.message || '';
  const a = data.plan_a;
  const b = data.plan_b;
  const d = data.deltas;
  if (badgeEl) {
    badgeEl.textContent = a ? `${a.mentor_grade} vs ${b?.mentor_grade || '–'}` : 'Save Plan A';
  }
  const fmtMoney = (v) => (v == null ? '–' : `$${fmt(Math.round(v))}`);
  const fmtDelta = (v, suffix = '', invertGood = false) => {
    if (v == null) return '<span class="delta-flat">–</span>';
    if (Math.abs(v) < 1e-6) return `<span class="delta-flat">0${suffix}</span>`;
    const cls = (invertGood ? v < 0 : v > 0) ? 'delta-good' : 'delta-bad';
    const sign = v > 0 ? '+' : '';
    const txt = suffix === '$'
      ? `${v > 0 ? '+$' : '-$'}${fmt(Math.round(Math.abs(v)))}`
      : `${sign}${typeof v === 'number' && !Number.isInteger(v) ? v.toFixed(1) : v}${suffix}`;
    return `<span class="${cls}">${txt}</span>`;
  };
  const srTxt = (v) => (v == null ? '–' : `${Number(v).toFixed(2)} : 1`);
  bodyEl.innerHTML = `
    <table class="bp-cmp-table">
      <thead><tr><th>Metric</th><th>${escHtml(a ? a.name : 'Plan A (unsaved)')}</th><th>${escHtml(b ? b.name : 'Plan B (Current)')}</th><th>Delta (B − A)</th></tr></thead>
      <tbody>
        <tr><td>Est. CAPEX</td><td>${a ? fmtMoney(a.total_capex_usd) : '–'}</td><td>${b ? fmtMoney(b.total_capex_usd) : '–'}</td><td>${fmtDelta(d?.capex_delta_usd, '$', true)}</td></tr>
        <tr><td>Build Time</td><td>${a ? `${Number(a.remaining_hours).toFixed(1)} h` : '–'}</td><td>${b ? `${Number(b.remaining_hours).toFixed(1)} h` : '–'}</td><td>${fmtDelta(d?.hours_delta, ' h', true)}</td></tr>
        <tr><td>Est. Strip Ratio</td><td>${srTxt(a?.est_strip_ratio)}</td><td>${srTxt(b?.est_strip_ratio)}</td><td>${fmtDelta(d?.strip_ratio_delta, '', true)}</td></tr>
        <tr><td>Mentor Grade</td><td>${a ? `${escHtml(a.mentor_grade)} (${a.mentor_score}/100)` : '–'}</td><td>${b ? `${escHtml(b.mentor_grade)} (${b.mentor_score}/100)` : '–'}</td><td>${fmtDelta(d?.score_delta, ' pts', false)}</td></tr>
        <tr><td>Planned Items</td><td>${a ? a.total_tasks : '–'}</td><td>${b ? b.total_tasks : '–'}</td><td>${fmtDelta(d?.tasks_delta, '', true)}</td></tr>
      </tbody>
    </table>
  `;
  panel.hidden = false;
  positionPanelBelowFeedback(panel);
}

async function openBlueprintCompare() {
  const r = await callTool('compare_blueprint_plans', {});
  if (r?.ok) renderBlueprintCompare(r);
}
$('btn-bp-compare')?.addEventListener('click', openBlueprintCompare);
$('btn-bp-cmp-refresh')?.addEventListener('click', openBlueprintCompare);
$('btn-bp-save-a')?.addEventListener('click', async () => {
  const r = await callTool('snapshot_blueprint_plan', { name: 'Plan A' });
  if (r?.ok) await openBlueprintCompare();
});
$('btn-bp-cmp-close')?.addEventListener('click', () => {
  if ($('bp-compare-panel')) $('bp-compare-panel').hidden = true;
});

// Stage V83: 3-Commodity Scenario Comparison Scorecard Modal
function renderScenarioScorecard(data) {
  const panel = $('scorecard-panel');
  const bodyEl = $('scorecard-body');
  const sumEl = $('scorecard-summary');
  if (!panel || !bodyEl) return;
  const rows = Array.isArray(data?.scenarios) ? data.scenarios : [];
  if (sumEl) sumEl.textContent = data?.message || 'Benchmarked starter scenarios.';
  const fmtMoney = (v) => `${v < 0 ? '-' : ''}$${fmt(Math.round(Math.abs(v || 0)))}`;
  bodyEl.innerHTML = `
    <table class="bp-cmp-table">
      <thead><tr><th>Scenario</th><th>Dug (t)</th><th>Milled (t)</th><th>CAPEX</th><th>Net CF</th><th>CO₂e (kg/t)</th><th>Action</th></tr></thead>
      <tbody>
        ${rows.map((r) => `
          <tr>
            <td>${escHtml(r.title)}</td>
            <td>${fmt(r.dug_t)}</td>
            <td>${fmt(r.ore_processed_t)}</td>
            <td>${fmtMoney(r.capex_usd)}</td>
            <td class="${r.net_cashflow_usd >= 0 ? 'delta-good' : 'delta-bad'}">${fmtMoney(r.net_cashflow_usd)}</td>
            <td>${Number(r.co2_kg_per_t || 0).toFixed(2)}</td>
            <td><button type="button" class="sm-btn sc-load-btn" data-sc="${escHtml(r.id)}">Load</button></td>
          </tr>
        `).join('')}
      </tbody>
    </table>
  `;
  bodyEl.querySelectorAll('.sc-load-btn').forEach((btn) => {
    btn.addEventListener('click', async () => {
      await callTool('load_scenario', { scenario_id: btn.dataset.sc });
      panel.hidden = true;
    });
  });
  panel.hidden = false;
  positionPanelBelowFeedback(panel);
}

async function openScenarioScorecard() {
  const panel = $('scorecard-panel');
  const bodyEl = $('scorecard-body');
  if (panel && bodyEl) {
    panel.hidden = false;
    bodyEl.textContent = 'Running 24 h benchmark across Gold, Copper, and Iron scenarios…';
    positionPanelBelowFeedback(panel);
  }
  const r = await callTool('compare_scenarios', { sim_hours: 24 });
  if (r?.ok) renderScenarioScorecard(r);
}
$('menu-compare-scenarios')?.addEventListener('click', openScenarioScorecard);
$('btn-scorecard-refresh')?.addEventListener('click', openScenarioScorecard);
$('btn-scorecard-close')?.addEventListener('click', () => {
  if ($('scorecard-panel')) $('scorecard-panel').hidden = true;
});

// Stage V62: Click-to-Focus Bottleneck Advisor Alerts
function focusFeedbackAlert(alertObj) {
  if (!alertObj) return false;
  const aid = String(alertObj.id || '');
  if (aid === 'blueprint_awaiting_approval') {
    openBlueprintMentor();
    return true;
  }
  if (aid === 'storm_surge_active') {
    $('menu-water-diagram')?.click();
    return true;
  }
  let focus = alertObj.focus || null;
  if (!focus) {
    const mDump = aid.match(/^dump_(?:full|high)_(\d+)$/);
    const mTsf = aid.match(/^tsf_(?:halt|throttle|setpoint_blocked)_(\d+)$/);
    const mPond = aid.match(/^pond_(?:overflow|high|setpoint_blocked)_(\d+)$/);
    const mPlant = aid.match(/^(?:met_mismatch|mill_starved|mill_low_feed)_(\d+)$/);
    if (mDump) focus = { type: 'dump', id: Number(mDump[1]) };
    else if (mTsf) focus = { type: 'tsf', id: Number(mTsf[1]) };
    else if (mPond) focus = { type: 'water_pond', id: Number(mPond[1]) };
    else if (mPlant) focus = { type: 'plant', id: Number(mPlant[1]) };
    else if (aid.startsWith('pit_') || aid.startsWith('fleet_')) focus = { type: 'pit', id: (S.lastLayout?.pits?.[0]?.id || 1) };
  }
  if (!focus) return false;
  const resolved = resolveHitItem(focus);
  if (!resolved) return false;
  const rect = resolved.item?.rect;
  if (Array.isArray(rect) && rect.length >= 4) {
    const cx = rect[0] + rect[2] * 0.5;
    const cy = rect[1] + rect[3] * 0.5;
    const cz = S.heights ? heightAt(cx, cy) : S.zRef;
    const span = Math.max(rect[2], rect[3], 60);
    glideCameraTo(toV(cx, cy, cz), toV(cx - span * 0.95, cy - span * 0.95, cz + Math.max(65, span * 0.85)), 0.72);
  }
  S.pinnedInspect = { type: resolved.type, id: resolved.id };
  renderInspector(resolved, true);
  return true;
}

$('feedback-strip')?.addEventListener('click', (ev) => {
  const pill = ev.target.closest('.fb-pill[data-alert-idx]');
  if (!pill) return;
  const idx = Number(pill.dataset.alertIdx);
  const al = (S.lastAlerts || [])[idx];
  if (al) focusFeedbackAlert(al);
});
$('feedback-strip')?.addEventListener('keydown', (ev) => {
  if (ev.key !== 'Enter' && ev.key !== ' ') return;
  const pill = ev.target.closest('.fb-pill[data-alert-idx]');
  if (!pill) return;
  ev.preventDefault();
  const idx = Number(pill.dataset.alertIdx);
  const al = (S.lastAlerts || [])[idx];
  if (al) focusFeedbackAlert(al);
});

// Save / Load project panel
async function refreshSavesList() {
  const sel = $('sel-load-name');
  if (!sel) return;
  try {
    const r = await fetch('/api/saves');
    const data = await r.json();
    const list = data.saves || [];
    sel.replaceChildren();
    if (!list.length) {
      const opt = document.createElement('option');
      opt.value = '';
      opt.textContent = 'No saved projects';
      sel.appendChild(opt);
    } else {
      for (const s of list) {
        const opt = document.createElement('option');
        opt.value = String(s.name ?? '');
        opt.textContent = `${s.name} (${s.pits} pits, ${(s.sim_time_s / 3600).toFixed(1)} h)`;
        sel.appendChild(opt);
      }
    }
  } catch (e) {
    log(`Error loading saves list: ${e.message}`);
  }
}

$('btn-save')?.addEventListener('click', async () => {
  const panel = $('save-panel');
  if (!panel) return;
  panel.hidden = !panel.hidden;
  if (!panel.hidden) await refreshSavesList();
});
$('btn-save-close')?.addEventListener('click', () => {
  const panel = $('save-panel');
  if (panel) panel.hidden = true;
});
$('btn-save-go')?.addEventListener('click', async () => {
  const name = ($('inp-save-name')?.value || 'project').trim() || 'project';
  try {
    const r = await post('/api/save', { name });
    if (r.reply) log(r.reply);
    await refreshSavesList();
    if ($('sel-load-name') && r.name) $('sel-load-name').value = r.name;
  } catch (e) {
    log(`Save failed: ${e.message}`);
  }
});
$('btn-load-go')?.addEventListener('click', async () => {
  const name = $('sel-load-name')?.value;
  if (!name) { log('No saved project selected.'); return; }
  try {
    const r = await post('/api/load', { name });
    if (r.reply) log(r.reply);
    if (r.reset) await loadFull();
    const panel = $('save-panel');
    if (panel) panel.hidden = true;
  } catch (e) {
    log(`Load failed: ${e.message}`);
  }
});
$('btn-confirm').addEventListener('click', () => command('confirm'));
$('btn-cancel').addEventListener('click', () => command('cancel'));
$('btn-clear-clicks').addEventListener('click', async () => {
  try {
    const r = await post('/api/clicks/clear', {});
    updateClicks(r.clicks);
    log('Cleared clicked points.');
  } catch (e) {
    log(`Error: ${e.message}`);
  }
});

// ---------------------------------------------------------------- graphical map toolbar
const RECT_TOOLS = new Set(['pit', 'dump', 'paf_dump', 'topsoil', 'stockpile', 'plant', 'tsf', 'water_pond', 'drill_grid', 'blast_strip']);
const POLYLINE_TOOLS = new Set(['road', 'conveyor', 'pipeline', 'diversion', 'drainage', 'water_pipe', 'reroute_road', 'reroute_water_pipe']);
const SINGLE_BUILD_TOOLS = new Set(['pit', 'dump', 'paf_dump', 'topsoil', 'stockpile', 'plant', 'tsf', 'water_pond', 'road', 'conveyor', 'pipeline', 'diversion', 'drainage', 'water_pipe', 'pump']);
const TOOL_TITLES = {
  orbit: 'Orbit',
  drill: 'Drill Hole',
  drill_grid: 'Drill Grid',
  pit: 'Pit',
  topsoil: 'Topsoil Pile',
  dump: 'Waste Dump',
  paf_dump: 'PAF Dump',
  stockpile: 'Ore Stockpile',
  plant: 'Processing Plant',
  tsf: 'TSF (Tailings)',
  road: 'Haul Road',
  conveyor: 'Ore Conveyor',
  pipeline: 'Slurry & Reclaim Pipe',
  water_pond: 'Water Pond',
  diversion: 'Diversion Channel',
  drainage: 'Drainage Channel',
  water_pipe: 'Water Pipe',
  pump: 'Pump Station',
  blast_strip: 'Blast Strip',
  assign: 'Assign & Cutoff',
};
const TOOL_HINTS = {
  orbit: '',
  drill: 'Click anywhere on the map to drill an exploration hole. Right-drag to pan.',
  drill_grid: 'Left-drag a rectangle on the map to drill an exploration grid. Esc to cancel.',
  pit: 'Left-drag a rectangle on the map to propose a stepped pit. Esc to cancel.',
  topsoil: 'Left-drag a rectangle to propose an organic Topsoil Stockpile (connect with a haul road before stripping topsoil).',
  dump: 'Left-drag a rectangle on the map to propose a NAF waste dump. Esc to cancel.',
  paf_dump: 'Left-drag a rectangle to propose an engineered PAF (sulfide) waste dump (90% less ARD).',
  stockpile: 'Left-drag a rectangle on the map to propose an ore stockpile. Esc to cancel.',
  plant: 'Left-drag a rectangle on the map to propose a processing plant (choose route below).',
  tsf: 'Left-drag a rectangle on the map to propose a Tailings Storage Facility. Esc to cancel.',
  road: 'Click waypoints on the map for a haul road; double-click or press Enter to propose.',
  conveyor: 'Click waypoints from an Ore Stockpile to a Plant (or click Auto-route link) to feed crushed ore to the mill.',
  pipeline: 'Click waypoints from a Plant to a TSF (or click Auto-route link) to carry tailings slurry out & reclaim water back.',
  water_pond: 'Left-drag a rectangle to propose a Contact Water Pond, Sediment Pond, or Evaporation Pond.',
  diversion: 'Click waypoints upgradient of pads/pit for a clean-water Diversion Channel (−50% site runoff). Double-click or Enter to propose.',
  drainage: 'Click waypoints from waste dumps/pads to a Water Pond for a gravity Drainage Channel. Double-click or Enter to propose.',
  water_pipe: 'Click waypoints between Pit, Water Ponds, or TSF for a pressurized HDPE Water Pipe. Double-click or Enter to propose.',
  pump: 'Click on the map near the pit or a pond to place a dewatering / booster Pump Station.',
  blast_strip: 'Left-drag a rectangle inside a pit to blast a strip on its current bench.',
  assign: 'Choose a pit, waste dump, optional ore stockpile, and optional PAF dump.',
};
const TOOL_COLORS = {
  pit: 0xf2b632,
  topsoil: 0x4ade80,
  dump: 0xffffff,
  paf_dump: 0xc084fc,
  stockpile: 0xffd54f,
  plant: 0x26c6da,
  tsf: 0x38bdf8,
  water_pond: 0x0ea5e9,
  diversion: 0x34d399,
  drainage: 0x38bdf8,
  water_pipe: 0x0284c7,
  pump: 0xfb923c,
  conveyor: 0xf59e0b,
  pipeline: 0x22d3ee,
  drill_grid: 0x4fc3f7,
  blast_strip: 0xff7043,
  road: 0xffe082,
};
const ROUTE_DEFAULTS = {
  cil: { tpd: 4000, rec: 92 },
  heap_leach: { tpd: 8000, rec: 82 },
  flotation: { tpd: 6000, rec: 88 },
  beneficiation: { tpd: 15000, rec: 90 },
};

function clearDragPreview() {
  removeGroup(S.dragGroup);
  S.dragGroup = null;
  S.dragStart = null;
}

function clearRoadDraft() {
  S.roadDraft = [];
  removeGroup(S.roadGroup);
  S.roadGroup = null;
  const cnt = $('road-pts-count');
  if (cnt) cnt.textContent = '0 waypoints';
}

function drawDragRect(p0, p1) {
  removeGroup(S.dragGroup);
  S.dragGroup = null;
  if (!p0 || !p1 || !S.heights) return;
  const x0 = Math.min(p0.x, p1.x), y0 = Math.min(p0.y, p1.y);
  const w = Math.abs(p1.x - p0.x), l = Math.abs(p1.y - p0.y);
  if (w < 0.5 && l < 0.5) return;
  const g = new THREE.Group();
  const colour = TOOL_COLORS[S.tool] || 0xf2b632;
  const lift = 1.0;
  const pts = [[x0, y0], [x0 + w, y0], [x0 + w, y0 + l], [x0, y0 + l], [x0, y0]]
    .map(([px, py]) => toV(px, py, heightAt(px, py) + lift));
  g.add(dashedLine(pts, colour));
  if (w > 1 && l > 1) {
    const fill = new THREE.Mesh(
      new THREE.PlaneGeometry(w, l),
      new THREE.MeshBasicMaterial({ color: colour, transparent: true, opacity: 0.16, side: THREE.DoubleSide })
    );
    fill.rotation.x = -Math.PI / 2;
    fill.position.copy(toV(x0 + w / 2, y0 + l / 2, heightAt(x0 + w / 2, y0 + l / 2) + 0.6));
    g.add(fill);
  }
  let caption = `${w.toFixed(0)} × ${l.toFixed(0)} m`;
  if (S.tool === 'drill_grid') {
    const sp = Math.max(1, Number($('opt-grid-spacing')?.value || 40));
    const nx = w > 0.1 ? Math.floor(w / sp + 1e-6) + 1 : 1;
    const ny = l > 0.1 ? Math.floor(l / sp + 1e-6) + 1 : 1;
    caption += ` (${nx * ny} holes)`;
  }
  const tag = label(caption, 'label label-click');
  tag.position.copy(toV(x0 + w / 2, y0 + l / 2, heightAt(x0 + w / 2, y0 + l / 2) + 4));
  g.add(tag);
  scene.add(g);
  S.dragGroup = g;
}

function snapOutsidePitRim(x, y) {
  const pits = S.lastLayout?.pits || [];
  const margin = 4.0;
  const maxX = S.nx * S.cell, maxY = S.ny * S.cell;
  let px = x, py = y;
  for (const pit of pits) {
    const [rx, ry, rw, rl] = pit.rect;
    if (px >= rx - 0.5 && px <= rx + rw + 0.5 && py >= ry - 0.5 && py <= ry + rl + 0.5) {
      const dists = [
        [Math.abs(px - rx), [Math.max(0, rx - margin), py]],
        [Math.abs(rx + rw - px), [Math.min(maxX, rx + rw + margin), py]],
        [Math.abs(py - ry), [px, Math.max(0, ry - margin)]],
        [Math.abs(ry + rl - py), [px, Math.min(maxY, ry + rl + margin)]],
      ];
      dists.sort((a, b) => a[0] - b[0]);
      [px, py] = dists[0][1];
    }
  }
  return [Number(px.toFixed(1)), Number(py.toFixed(1))];
}

function segmentCrossesRect(a, b, rect) {
  const [rx0, ry0, rw, rl] = rect;
  const rx1 = rx0 + rw, ry1 = ry0 + rl;
  const dx = b[0] - a[0], dy = b[1] - a[1];
  const eps = 1e-6;
  let t0 = 0, t1 = 1;
  if (Math.abs(dx) <= eps) {
    if (!(rx0 + eps < a[0] && a[0] < rx1 - eps)) return false;
  } else {
    const tx1 = (rx0 - a[0]) / dx, tx2 = (rx1 - a[0]) / dx;
    t0 = Math.max(t0, Math.min(tx1, tx2));
    t1 = Math.min(t1, Math.max(tx1, tx2));
  }
  if (Math.abs(dy) <= eps) {
    if (!(ry0 + eps < a[1] && a[1] < ry1 - eps)) return false;
  } else {
    const ty1 = (ry0 - a[1]) / dy, ty2 = (ry1 - a[1]) / dy;
    t0 = Math.max(t0, Math.min(ty1, ty2));
    t1 = Math.min(t1, Math.max(ty1, ty2));
  }
  return t1 - t0 > eps;
}

function findCrossedPit(pts) {
  const pits = S.lastLayout?.pits || [];
  for (const pit of pits) {
    for (let i = 0; i < pts.length - 1; i++) {
      if (segmentCrossesRect(pts[i], pts[i + 1], pit.rect)) return pit.id;
    }
  }
  return null;
}

function drawRoadDraft() {
  removeGroup(S.roadGroup);
  S.roadGroup = null;
  const cnt = $('road-pts-count');
  if (cnt) cnt.textContent = `${S.roadDraft.length} waypoint${S.roadDraft.length === 1 ? '' : 's'}`;
  if (!S.roadDraft.length || !S.heights) return;
  const g = new THREE.Group();
  const lift = 1.0;
  const hoverSnapped = S.hoverPt
    ? (S.tool === 'road' ? snapOutsidePitRim(S.hoverPt.x, S.hoverPt.y) : [S.hoverPt.x, S.hoverPt.y])
    : null;
  const allPts = hoverSnapped ? [...S.roadDraft, hoverSnapped] : S.roadDraft;
  const crossedPit = (S.tool === 'road' && allPts.length >= 2) ? findCrossedPit(allPts) : null;
  const lineColour = crossedPit != null ? 0xf87171 : (TOOL_COLORS[S.tool] || TOOL_COLORS.road);
  if (allPts.length >= 2) {
    const vecs = allPts.map(([px, py]) => toV(px, py, heightAt(px, py) + lift));
    g.add(dashedLine(vecs, lineColour));
  }
  let totalLen = 0;
  for (let i = 0; i < S.roadDraft.length; i++) {
    const [px, py] = S.roadDraft[i];
    if (i > 0) totalLen += Math.hypot(px - S.roadDraft[i - 1][0], py - S.roadDraft[i - 1][1]);
    const dot = new THREE.Mesh(
      new THREE.SphereGeometry(1.4, 10, 10),
      new THREE.MeshLambertMaterial({ color: lineColour })
    );
    dot.position.copy(toV(px, py, heightAt(px, py) + 1.4));
    g.add(dot);
  }
  const last = S.roadDraft[S.roadDraft.length - 1];
  const toolCaption = TOOL_TITLES[S.tool] || 'Road';
  const caption = crossedPit != null
    ? `Crosses Pit ${crossedPit} — add a waypoint around the pit rim`
    : `${toolCaption}: ${S.roadDraft.length} pts (${totalLen.toFixed(0)} m) — Finish / Enter / dbl-click`;
  const tag = label(caption, 'label label-click');
  tag.position.copy(toV(last[0], last[1], heightAt(last[0], last[1]) + 5));
  g.add(tag);
  scene.add(g);
  S.roadGroup = g;
}

function refreshAssignOptions() {
  const layout = S.lastLayout;
  const selPit = $('sel-assign-pit');
  const selDump = $('sel-assign-dump');
  const selSp = $('sel-assign-stockpile');
  const selPaf = $('sel-assign-paf');
  if (!layout || !selPit || !selDump || !selSp) return;

  const prevPit = selPit.value, prevDump = selDump.value, prevSp = selSp.value;
  const prevPaf = selPaf ? selPaf.value : '';
  const pits = layout.pits || [];
  const wasteDumps = (layout.dumps || []).filter((d) => d.kind === 'waste' && d.waste_class !== 'paf');
  const pafDumps = (layout.dumps || []).filter((d) => d.waste_class === 'paf');
  const orePads = (layout.dumps || []).filter((d) => d.kind === 'ore');

  selPit.innerHTML = pits.length
    ? pits.map((p) => `<option value="${p.id}">Pit ${p.id}</option>`).join('')
    : '<option value="">None</option>';
  selDump.innerHTML = wasteDumps.length
    ? wasteDumps.map((d) => `<option value="${d.id}">Waste dump ${d.id}</option>`).join('')
    : '<option value="">None</option>';
  selSp.innerHTML = '<option value="">None (waste only)</option>' +
    orePads.map((d) => `<option value="${d.id}">Ore stockpile ${d.id}</option>`).join('');
  if (selPaf) {
    selPaf.innerHTML = '<option value="">None (co-dispose)</option>' +
      pafDumps.map((d) => `<option value="${d.id}">PAF dump ${d.id}</option>`).join('');
  }

  if (prevPit && [...selPit.options].some((o) => o.value === prevPit)) selPit.value = prevPit;
  if (prevDump && [...selDump.options].some((o) => o.value === prevDump)) selDump.value = prevDump;
  if (prevSp && [...selSp.options].some((o) => o.value === prevSp)) selSp.value = prevSp;
  else if (orePads.length) selSp.value = String(orePads[0].id);
  if (selPaf) {
    if (prevPaf && [...selPaf.options].some((o) => o.value === prevPaf)) selPaf.value = prevPaf;
    else if (pafDumps.length) selPaf.value = String(pafDumps[0].id);
  }
}

function syncLayoutOffsets() {
  const root = document.documentElement.style;
  const bar = $('topbar');
  if (bar) {
    root.setProperty('--top-offset', `${Math.ceil(bar.getBoundingClientRect().bottom + 8)}px`);
  }
  const isPhone = window.innerWidth <= 700;
  const tb = $('toolbar');
  if (tb) {
    root.setProperty('--left-offset', isPhone ? '8px' : `${Math.ceil(tb.getBoundingClientRect().right + 8)}px`);
  }
  const st = $('stats');
  if (st) {
    root.setProperty('--right-offset', isPhone ? '8px' : `${Math.ceil(st.getBoundingClientRect().width + 18)}px`);
  }
  const con = $('console');
  if (con) {
    root.setProperty('--bottom-offset', `${Math.ceil(con.getBoundingClientRect().height + 18)}px`);
  }
}

function setPanelCollapsed(panel, collapsed) {
  if (!panel) return;
  panel.classList.toggle('collapsed', Boolean(collapsed));
  const btn = panel.querySelector(':scope > .panel-head .btn-collapse');
  if (btn) {
    btn.textContent = collapsed ? '▸' : '▾';
    btn.setAttribute('aria-expanded', String(!collapsed));
  }
  syncLayoutOffsets();
}

document.querySelectorAll('.panel > .panel-head').forEach((head) => {
  head.addEventListener('click', (e) => {
    if (e.target.closest('button') && !e.target.closest('.btn-collapse')) return;
    const panel = head.closest('.panel');
    if (panel) setPanelCollapsed(panel, !panel.classList.contains('collapsed'));
  });
});

syncLayoutOffsets();
window.addEventListener('resize', syncLayoutOffsets);
if (typeof ResizeObserver !== 'undefined') {
  const ro = new ResizeObserver(syncLayoutOffsets);
  ['topbar', 'toolbar', 'stats', 'console'].forEach((id) => {
    const el = $(id);
    if (el) ro.observe(el);
  });
}

function setTool(name) {
  S.tool = name;
  clearDragPreview();
  clearRoadDraft();
  if (name !== 'orbit') {
    S.pinnedInspect = null;
    renderInspector(null, false);
  }
  const isDraw = name !== 'orbit' && name !== 'assign';
  document.body.classList.toggle('draw-mode', isDraw);
  controls.enableRotate = !isDraw;

  document.querySelectorAll('.tool-btn').forEach((btn) => {
    btn.classList.toggle('active', btn.dataset.tool === name);
  });
  const modeBadge = $('active-mode');
  const modeName = $('active-mode-name');
  if (modeName) modeName.textContent = name === 'orbit' ? 'Orbit' : (TOOL_TITLES[name] || name);
  if (modeBadge) modeBadge.classList.toggle('drawing', name !== 'orbit');
  const opts = $('tool-options');
  if (opts) {
    opts.hidden = name === 'orbit';
    if (name !== 'orbit') setPanelCollapsed(opts, false);
    const title = $('tool-opt-title');
    if (title) title.textContent = TOOL_TITLES[name] || name;
    const hint = $('tool-hint');
    if (hint) hint.textContent = TOOL_HINTS[name] || '';
    opts.querySelectorAll('.opt-group').forEach((grp) => {
      const list = (grp.dataset.for || '').split(/\s+/);
      grp.hidden = !list.includes(name);
    });
  }
  if (name === 'topsoil' && $('opt-pad-lift')) {
    $('opt-pad-lift').value = '5';
  } else if ((name === 'dump' || name === 'stockpile' || name === 'paf_dump') && $('opt-pad-lift')) {
    $('opt-pad-lift').value = '10';
  }
  if (name === 'plant') {
    const selRt = $('opt-plant-route');
    if (selRt && S.defaultRoute) {
      selRt.value = S.defaultRoute;
      const d = ROUTE_DEFAULTS[selRt.value];
      if (d) {
        if ($('opt-plant-tpd')) $('opt-plant-tpd').value = String(d.tpd);
        if ($('opt-plant-rec')) $('opt-plant-rec').value = String(d.rec);
      }
    }
  }
  if ($('link-autoroute-row')) {
    $('link-autoroute-row').hidden = !(name === 'conveyor' || name === 'pipeline' || name === 'road');
    if ($('btn-link-autoroute')) {
      $('btn-link-autoroute').textContent = name === 'road' ? 'Auto-route haul roads' : 'Auto-route link';
    }
  }
  if (name === 'assign') {
    refreshAssignOptions();
    const inp = $('opt-cutoff');
    if (inp) inp.value = String(S.cutoffGrade);
  }
}

async function finishRoadDraft() {
  if (S.roadDraft.length < 2) {
    log('Need at least 2 waypoints.');
    return;
  }
  const pts = S.roadDraft.map(([x, y]) => [Number(x.toFixed(1)), Number(y.toFixed(1))]);
  let r;
  if (S.tool === 'reroute_road' && S.rerouteTarget?.type === 'road') {
    r = await callTool('reroute_haul_road', { road_id: S.rerouteTarget.id, points: pts, staged_blueprint: true });
    if (r.ok) { clearRoadDraft(); S.rerouteTarget = null; setTool('orbit'); }
    return;
  }
  if (S.tool === 'reroute_water_pipe' && S.rerouteTarget?.type === 'water_pipe') {
    r = await callTool('reroute_water_pipe', { pipe_id: S.rerouteTarget.id, points: pts, staged_blueprint: true });
    if (r.ok) { clearRoadDraft(); S.rerouteTarget = null; setTool('orbit'); }
    return;
  }
  if (S.tool === 'conveyor') {
    r = await callTool('propose_conveyor', { points: pts });
  } else if (S.tool === 'pipeline') {
    r = await callTool('propose_pipeline', { points: pts });
  } else if (S.tool === 'diversion' || S.tool === 'drainage') {
    r = await callTool('propose_channel', { points: pts, kind: S.tool });
  } else if (S.tool === 'water_pipe') {
    r = await callTool('propose_water_pipe', { points: pts });
  } else {
    r = await callTool('propose_haul_road', { points: pts });
  }
  if (r.ok) clearRoadDraft();
}

function findPitForRect(x, y, w, l) {
  const pits = S.lastLayout?.pits || [];
  if (!pits.length) return null;
  if (pits.length === 1) return pits[0].id;
  const hit = pits.find((p) => {
    const [px, py, pw, pl] = p.rect;
    return x < px + pw && x + w > px && y < py + pl && y + l > py;
  });
  return hit ? hit.id : pits[0].id;
}

function updatePitSlopePreview() {
  const el = $('pit-slope-preview');
  if (!el) return;
  const bh = 5.0;
  const batter = Math.min(90, Math.max(20, Number($('opt-pit-batter')?.value || 70)));
  const berm = Math.max(0, Number($('opt-pit-berm')?.value || 4));
  const sb = (Math.abs(batter - 90) < 1e-6 ? 0 : bh / Math.tan((batter * Math.PI) / 180)) + berm;
  const osa = sb <= 1e-6 ? 90 : (Math.atan2(bh, sb) * 180) / Math.PI;
  const risk = osa > 55 ? 'steep — collapse risk!' : (osa > 47 ? 'moderate — monitor' : 'stepped — stable');
  el.textContent = `Overall slope: ${osa.toFixed(1)}° · ${sb.toFixed(1)} m/bench (${risk})`;
  el.className = osa > 55 ? 'neg' : (osa > 47 ? 'warn' : 'pos');
}
$('opt-pit-batter')?.addEventListener('input', updatePitSlopePreview);
$('opt-pit-berm')?.addEventListener('input', updatePitSlopePreview);
$('opt-pit-depth')?.addEventListener('input', updatePitSlopePreview);
updatePitSlopePreview();

document.querySelectorAll('.tool-btn').forEach((btn) => {
  btn.addEventListener('click', () => setTool(btn.dataset.tool));
});
$('btn-tool-close')?.addEventListener('click', () => setTool('orbit'));
$('btn-road-finish')?.addEventListener('click', finishRoadDraft);
$('btn-road-undo')?.addEventListener('click', () => { S.roadDraft.pop(); drawRoadDraft(); });
$('btn-road-clear')?.addEventListener('click', clearRoadDraft);
$('btn-link-autoroute')?.addEventListener('click', async () => {
  if (S.tool === 'reroute_road' && S.rerouteTarget?.type === 'road') {
    r = await callTool('reroute_haul_road', { road_id: S.rerouteTarget.id, points: pts, staged_blueprint: true });
    if (r.ok) { clearRoadDraft(); S.rerouteTarget = null; setTool('orbit'); }
    return;
  }
  if (S.tool === 'reroute_water_pipe' && S.rerouteTarget?.type === 'water_pipe') {
    r = await callTool('reroute_water_pipe', { pipe_id: S.rerouteTarget.id, points: pts, staged_blueprint: true });
    if (r.ok) { clearRoadDraft(); S.rerouteTarget = null; setTool('orbit'); }
    return;
  }
  if (S.tool === 'conveyor') {
    const r = await callTool('propose_conveyor', {});
    if (r.ok) clearRoadDraft();
  } else if (S.tool === 'pipeline') {
    const r = await callTool('propose_pipeline', {});
    if (r.ok) clearRoadDraft();
  } else if (S.tool === 'road') {
    const r = await callTool('propose_auto_roads', {});
    if (r.ok) clearRoadDraft();
  }
});
$('menu-auto-roads')?.addEventListener('click', () => callTool('propose_auto_roads', {}));
$('btn-autoroute-roads')?.addEventListener('click', (e) => {
  e.stopPropagation();
  callTool('propose_auto_roads', {});
});
$('opt-plant-route')?.addEventListener('change', (e) => {
  const d = ROUTE_DEFAULTS[e.target.value];
  if (d) {
    if ($('opt-plant-tpd')) $('opt-plant-tpd').value = String(d.tpd);
    if ($('opt-plant-rec')) $('opt-plant-rec').value = String(d.rec);
  }
});
$('opt-pond-kind')?.addEventListener('change', (e) => {
  if ($('opt-pond-depth')) {
    $('opt-pond-depth').value = e.target.value === 'evap_pond' ? '2.5' : '4';
  }
});
$('btn-assign-go')?.addEventListener('click', async () => {
  const pitId = Number($('sel-assign-pit').value);
  const dumpId = Number($('sel-assign-dump').value);
  const spVal = $('sel-assign-stockpile').value;
  const pafVal = $('sel-assign-paf')?.value;
  if (!pitId || !dumpId) {
    log('Build a pit and waste dump first before assigning.');
    return;
  }
  const args = { pit_id: pitId, dump_id: dumpId };
  if (spVal) args.stockpile_id = Number(spVal);
  if (pafVal) args.paf_dump_id = Number(pafVal);
  await callTool('assign_excavator', args);
});
$('btn-cutoff-set')?.addEventListener('click', async () => {
  const val = Number($('opt-cutoff').value);
  await callTool('set_cutoff', { grade_gt: val });
});
// Standard desktop-style top Menu Bar dropdown interactions
function closeAllMenus() {
  document.querySelectorAll('.menu-item.open').forEach((item) => {
    item.classList.remove('open');
    const trig = item.querySelector('.menu-trigger');
    const dd = item.querySelector('.menu-dropdown');
    if (trig) trig.setAttribute('aria-expanded', 'false');
    if (dd) dd.hidden = true;
  });
}

function openMenuItem(item) {
  closeAllMenus();
  if (!item) return;
  item.classList.add('open');
  const trig = item.querySelector('.menu-trigger');
  const dd = item.querySelector('.menu-dropdown');
  if (trig) trig.setAttribute('aria-expanded', 'true');
  if (dd) dd.hidden = false;
}

let hoverOpenedItem = null;
let hoverOpenedAt = 0;

document.querySelectorAll('.menu-item').forEach((item) => {
  const trig = item.querySelector('.menu-trigger');
  if (!trig) return;
  trig.addEventListener('click', (e) => {
    e.stopPropagation();
    const wasOpen = item.classList.contains('open');
    if (wasOpen && !(hoverOpenedItem === item && performance.now() - hoverOpenedAt < 400)) {
      closeAllMenus();
    } else {
      hoverOpenedItem = null;
      openMenuItem(item);
    }
  });
  trig.addEventListener('mouseenter', () => {
    if (document.querySelector('.menu-item.open') && !item.classList.contains('open')) {
      openMenuItem(item);
      hoverOpenedItem = item;
      hoverOpenedAt = performance.now();
    }
  });
});

document.addEventListener('click', (e) => {
  if (!e.target.closest('.menu-item')) closeAllMenus();
});

document.querySelectorAll('.menu-dropdown .menu-action').forEach((btn) => {
  btn.addEventListener('click', () => {
    closeAllMenus();
  });
});

document.querySelectorAll('[data-toggle-panel]').forEach((btn) => {
  btn.addEventListener('click', () => {
    const panel = $(btn.dataset.togglePanel);
    if (panel) setPanelCollapsed(panel, !panel.classList.contains('collapsed'));
  });
});

document.querySelectorAll('[data-proxy-click]').forEach((btn) => {
  btn.addEventListener('click', () => {
    $(btn.dataset.proxyClick)?.click();
  });
});

document.querySelectorAll('[data-open-tool]').forEach((btn) => {
  btn.addEventListener('click', () => {
    setTool(btn.dataset.openTool);
  });
});

document.querySelectorAll('[data-skip]').forEach((btn) => {
  btn.addEventListener('click', async () => {
    const spec = btn.dataset.skip;
    if (!spec || skipBusy) return;
    skipBusy = true;
    if ($('sel-skip')) $('sel-skip').disabled = true;
    try {
      await command(`advance ${spec}`);
    } finally {
      skipBusy = false;
      if ($('sel-skip')) $('sel-skip').disabled = false;
    }
  });
});

document.querySelectorAll('[data-cam-preset]').forEach((btn) => {
  btn.addEventListener('click', () => {
    callTool('control_camera', { preset: btn.dataset.camPreset });
  });
});

$('menu-clear-clicks')?.addEventListener('click', () => {
  $('btn-clear-clicks')?.click();
});

$('active-mode')?.addEventListener('click', () => {
  if (S.tool !== 'orbit') setTool('orbit');
});

window.addEventListener('keydown', (ev) => {
  const tag = (ev.target && ev.target.tagName) || '';
  if (ev.key === 'Escape') {
    // Dismiss topmost visible modal/dialog panel first (WCAG 2.1 keyboard accessibility)
    const modalCloses = [
      ['event-modal', 'btn-event-close'],
      ['mentor-panel', 'btn-mentor-close'],
      ['bp-schedule-panel', 'btn-bp-sched-close'],
      ['bp-compare-panel', 'btn-bp-cmp-close'],
      ['scorecard-panel', 'btn-scorecard-close'],
      ['campaign-panel', 'btn-campaign-close'],
      ['save-panel', 'btn-save-close'],
      ['water-diagram-panel', 'btn-wb-close'],
      ['corelog-panel', 'btn-corelog-close'],
      ['subsurface-panel', 'btn-sub-close'],
    ];
    for (const [panelId, closeId] of modalCloses) {
      const panel = document.getElementById(panelId);
      const closeBtn = document.getElementById(closeId);
      if (panel && !panel.hidden && closeBtn) {
        closeBtn.click();
        ev.preventDefault();
        return;
      }
    }
    const inspClose = document.getElementById('btn-insp-close');
    if (inspClose && !inspClose.hidden) {
      inspClose.click();
      ev.preventDefault();
      return;
    }
    if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') {
      ev.target.blur();
      return;
    }
    if (document.querySelector('.menu-item.open')) closeAllMenus();
    else if (S.roadDraft.length) clearRoadDraft();
    else if (S.dragStart) clearDragPreview();
    else if (S.tool !== 'orbit') setTool('orbit');
    return;
  }
  if (tag === 'INPUT' || tag === 'SELECT' || tag === 'TEXTAREA') return;
  if (ev.key === 'Enter' && POLYLINE_TOOLS.has(S.tool) && S.roadDraft.length >= 2) {
    ev.preventDefault();
    finishRoadDraft();
  }
});

// Voice input via browser Web Speech API (Phase 7 + continuous pause-tolerant dictation).
(function initVoice() {
  const btn = $('btn-voice');
  if (!btn) return;
  const SpeechRec = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!SpeechRec) {
    btn.disabled = true;
    btn.title = 'Voice input requires a browser supporting Web Speech API (Chrome / Edge).';
    return;
  }
  const SILENCE_MS = 2800; // Wait 2.8 s of silence before auto-sending so natural pauses don't cut off
  const rec = new SpeechRec();
  rec.lang = 'en-US';
  rec.interimResults = true;
  rec.continuous = true;
  let active = false;
  let finalText = '';
  let interimText = '';
  let silenceTimer = null;

  const clearTimer = () => {
    if (silenceTimer !== null) {
      clearTimeout(silenceTimer);
      silenceTimer = null;
    }
  };

  const setListening = (on) => {
    active = on;
    btn.classList.toggle('listening', on);
    btn.textContent = on ? 'Stop & Send' : 'Voice';
    btn.title = on
      ? 'Click to stop dictating and send immediately (or pause 2.8 s to auto-send)'
      : 'Click to dictate with continuous speech (tolerates pauses; auto-sends after 2.8 s silence or click Stop & Send)';
  };

  const flushAndSend = () => {
    clearTimer();
    const spoken = ($('cmd').value || `${finalText} ${interimText}`).trim();
    finalText = '';
    interimText = '';
    if (active) {
      active = false;
      try { rec.stop(); } catch {}
    }
    setListening(false);
    if (spoken) {
      $('cmd').value = '';
      say(spoken);
    }
  };

  // If the user hits Enter / Send manually while listening, cancel timer & stop mic cleanly
  $('cmd-form')?.addEventListener('submit', () => {
    clearTimer();
    finalText = '';
    interimText = '';
    if (active) {
      active = false;
      try { rec.stop(); } catch {}
      setListening(false);
    }
  }, true);

  rec.addEventListener('result', (ev) => {
    if (!active) return;
    let builtFinal = '';
    let builtInterim = '';
    for (let i = 0; i < ev.results.length; i++) {
      const chunk = ev.results[i][0].transcript;
      if (ev.results[i].isFinal) builtFinal += chunk + ' ';
      else builtInterim += chunk;
    }
    finalText = builtFinal.trim();
    interimText = builtInterim.trim();
    const combined = [finalText, interimText].filter(Boolean).join(' ').trim();
    $('cmd').value = combined;

    // Reset silence timer on every spoken update so natural pauses never cut off early
    clearTimer();
    if (combined) {
      silenceTimer = setTimeout(() => {
        if (active) flushAndSend();
      }, SILENCE_MS);
    }
  });

  rec.addEventListener('error', (ev) => {
    if (ev.error === 'no-speech' && active) return; // ignore brief silence notifications
    clearTimer();
    if (ev.error !== 'aborted') log(`Voice error: ${ev.error}`);
    setListening(false);
  });

  rec.addEventListener('end', () => {
    if (active) {
      // Browser ended recognition after a long pause — send any captured dictation cleanly
      flushAndSend();
    } else {
      clearTimer();
      setListening(false);
    }
  });

  btn.addEventListener('click', () => {
    if (active) {
      flushAndSend();
    } else {
      finalText = '';
      interimText = '';
      clearTimer();
      try {
        rec.start();
        setListening(true);
      } catch (e) {
        log(`Voice error: ${e.message}`);
        setListening(false);
      }
    }
  });
})();

// Cursor readout, click coordinates, and graphical map drawing.
const raycaster = new THREE.Raycaster();
const groundPlane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);
function pick(ev) {
  if (!S.heights) return null;
  const r = renderer.domElement.getBoundingClientRect();
  const ndc = new THREE.Vector2(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
  raycaster.setFromCamera(ndc, camera);
  let hit = null;
  if (S.terrain) {
    const hits = raycaster.intersectObject(S.terrain, false);
    if (hits.length) hit = hits[0].point;
  }
  if (!hit) {
    hit = new THREE.Vector3();
    if (!raycaster.ray.intersectPlane(groundPlane, hit)) return null;
  }
  const x = hit.x, y = -hit.z;
  if (x < 0 || y < 0 || x > S.nx * S.cell || y > S.ny * S.cell) return null;
  return { x, y, z: heightAt(x, y) };
}
// Stage V63: Mobile touch-gesture tracking (pinch-zoom, two-finger pan, accidental-tap guard & long-press inspect)
const _activePointers = new Map();
let _multiTouchActive = false;
let _longPressTimer = null;
let _longPressFired = false;

function cancelLongPress() {
  if (_longPressTimer) {
    clearTimeout(_longPressTimer);
    _longPressTimer = null;
  }
}

renderer.domElement.addEventListener('pointermove', (ev) => {
  if (_activePointers.has(ev.pointerId)) {
    const prev = _activePointers.get(ev.pointerId);
    if (Math.hypot(ev.clientX - prev.x, ev.clientY - prev.y) > 10) cancelLongPress();
    _activePointers.set(ev.pointerId, { x: ev.clientX, y: ev.clientY, type: ev.pointerType });
  }
  if (_multiTouchActive) {
    clearDragPreview();
    return;
  }
  const p = pick(ev);
  S.hoverPt = p;
  $('cursor').textContent = p ? `x ${p.x.toFixed(0)} m, y ${p.y.toFixed(0)} m, z ${p.z.toFixed(1)} m` : 'x –, y –';
  if (S.dragStart && p && RECT_TOOLS.has(S.tool)) {
    drawDragRect(S.dragStart, p);
  } else if (POLYLINE_TOOLS.has(S.tool) && S.roadDraft.length) {
    drawRoadDraft();
  } else if (S.tool === 'orbit' && !S.pinnedInspect && ev.pointerType !== 'touch') {
    const hit = p ? hitTestComponent(p.x, p.y) : null;
    renderInspector(hit, false);
  }
});
let downAt = null;
renderer.domElement.addEventListener('pointerdown', (ev) => {
  _activePointers.set(ev.pointerId, { x: ev.clientX, y: ev.clientY, type: ev.pointerType });
  if (_activePointers.size >= 2) {
    _multiTouchActive = true;
    downAt = null;
    cancelLongPress();
    clearDragPreview();
    return;
  }
  if (ev.button !== 0) return;
  _longPressFired = false;
  downAt = [ev.clientX, ev.clientY];
  if (RECT_TOOLS.has(S.tool)) {
    const p = pick(ev);
    if (p) S.dragStart = p;
  } else if (ev.pointerType === 'touch' && S.tool === 'orbit') {
    cancelLongPress();
    const snapEv = { clientX: ev.clientX, clientY: ev.clientY };
    _longPressTimer = setTimeout(() => {
      _longPressTimer = null;
      if (_multiTouchActive || _activePointers.size !== 1) return;
      const p = pick(snapEv);
      const hit = p ? hitTestComponent(p.x, p.y) : null;
      if (hit) {
        _longPressFired = true;
        S.pinnedInspect = { type: hit.type, id: hit.id };
        renderInspector(hit, true);
        if (navigator.vibrate) try { navigator.vibrate(15); } catch {}
      }
    }, 480);
  }
});
renderer.domElement.addEventListener('pointercancel', (ev) => {
  _activePointers.delete(ev.pointerId);
  cancelLongPress();
  clearDragPreview();
  downAt = null;
  if (_activePointers.size === 0) _multiTouchActive = false;
});
renderer.domElement.addEventListener('pointerup', async (ev) => {
  _activePointers.delete(ev.pointerId);
  cancelLongPress();
  if (_multiTouchActive) {
    downAt = null;
    clearDragPreview();
    if (_activePointers.size === 0) _multiTouchActive = false;
    return;
  }
  if (_longPressFired) {
    _longPressFired = false;
    downAt = null;
    return;
  }
  if (ev.button !== 0 || !downAt) {
    downAt = null;
    clearDragPreview();
    return;
  }
  const moved = Math.hypot(ev.clientX - downAt[0], ev.clientY - downAt[1]);
  const tapTol = ev.pointerType === 'touch' ? 12 : 5;
  downAt = null;
  const p = pick(ev);

  if (RECT_TOOLS.has(S.tool)) {
    const p0 = S.dragStart;
    clearDragPreview();
    if (!p0 || !p) return;
    const x = Number(Math.min(p0.x, p.x).toFixed(1));
    const y = Number(Math.min(p0.y, p.y).toFixed(1));
    const width = Number(Math.abs(p.x - p0.x).toFixed(1));
    const length = Number(Math.abs(p.y - p0.y).toFixed(1));
    if (width < 2 || length < 2) {
      log('Drag a larger rectangle on the map (at least 2 m × 2 m).');
      return;
    }
    if (S.tool === 'pit') {
      await callTool('propose_pit', {
        x, y, width, length,
        depth: Number($('opt-pit-depth').value || 20),
        batter_angle_deg: Number($('opt-pit-batter').value || 70),
        berm_width_m: Number($('opt-pit-berm').value || 4),
      });
    } else if (S.tool === 'dump') {
      await callTool('propose_dump', { x, y, width, length, lift_height: Number($('opt-pad-lift').value || 10) });
    } else if (S.tool === 'paf_dump') {
      await callTool('propose_paf_dump', { x, y, width, length, lift_height: Number($('opt-pad-lift').value || 10) });
    } else if (S.tool === 'topsoil') {
      await callTool('propose_topsoil_stockpile', { x, y, width, length, lift_height: Number($('opt-pad-lift').value || 5) });
    } else if (S.tool === 'stockpile') {
      await callTool('propose_stockpile', { x, y, width, length, lift_height: Number($('opt-pad-lift').value || 10) });
    } else if (S.tool === 'plant') {
      await callTool('propose_plant', {
        x, y, width, length,
        route: $('opt-plant-route')?.value || S.defaultRoute || 'cil',
        throughput_tpd: Number($('opt-plant-tpd').value || 4000),
        recovery: Number($('opt-plant-rec').value || 92) / 100,
      });
    } else if (S.tool === 'tsf') {
      await callTool('propose_tsf', {
        x, y, width, length,
        dam_height_m: Number($('opt-tsf-dam').value || 15),
      });
    } else if (S.tool === 'water_pond') {
      await callTool('propose_water_pond', {
        x, y, width, length,
        kind: $('opt-pond-kind')?.value || 'contact_pond',
        depth_m: Number($('opt-pond-depth')?.value || 4),
      });
    } else if (S.tool === 'drill_grid') {
      await callTool('drill_grid', {
        x, y, width, length,
        spacing_m: Number($('opt-grid-spacing').value || 40),
        depth_m: Number($('opt-grid-depth').value || 50),
      });
    } else if (S.tool === 'blast_strip') {
      const pid = findPitForRect(x, y, width, length);
      if (pid == null) { log('Build a pit before blasting a strip.'); return; }
      await callTool('blast_strip', { pit_id: pid, x, y, width, length, require_prestrip: true });
    }
    return;
  }

  if (moved > tapTol || !p) return;

  if (S.tool === 'drill') {
    await callTool('drill', {
      x: Number(p.x.toFixed(1)),
      y: Number(p.y.toFixed(1)),
      depth_m: Number($('opt-drill-depth').value || 50),
    });
    return;
  }

  if (S.tool === 'pump') {
    await callTool('propose_pump', {
      x: Number(p.x.toFixed(1)),
      y: Number(p.y.toFixed(1)),
      capacity_m3_day: Number($('opt-pump-cap')?.value || 3000),
    });
    return;
  }

  if (POLYLINE_TOOLS.has(S.tool)) {
    const [rx, ry] = S.tool === 'road' ? snapOutsidePitRim(p.x, p.y) : [p.x, p.y];
    const prev = S.roadDraft[S.roadDraft.length - 1];
    if (!prev || Math.hypot(rx - prev[0], ry - prev[1]) > 1.5) {
      S.roadDraft.push([rx, ry]);
      drawRoadDraft();
    }
    return;
  }

  // Orbit mode: clicking a built component pins/unpins its live inspector card
  if (S.tool === 'orbit') {
    const hit = hitTestComponent(p.x, p.y);
    if (hit) {
      if (S.pinnedInspect && S.pinnedInspect.type === hit.type && S.pinnedInspect.id === hit.id) {
        S.pinnedInspect = null;
        renderInspector(hit, false);
      } else {
        S.pinnedInspect = { type: hit.type, id: hit.id };
        renderInspector(hit, true);
      }
      return;
    } else if (S.pinnedInspect) {
      S.pinnedInspect = null;
      renderInspector(null, false);
    }
  }

  // Default Orbit / Assign mode on empty ground: drop numbered P1-P10 marker
  try {
    const r = await post('/api/click', { x: Number(p.x.toFixed(1)), y: Number(p.y.toFixed(1)) });
    updateClicks(r.clicks);
    log(`Clicked P${r.clicks.length}: x ${p.x.toFixed(1)} m, y ${p.y.toFixed(1)} m, z ${p.z.toFixed(1)} m`);
  } catch (e) {
    log(`Error: ${e.message}`);
  }
});
renderer.domElement.addEventListener('dblclick', () => {
  if (POLYLINE_TOOLS.has(S.tool) && S.roadDraft.length >= 2) finishRoadDraft();
});

// ---------------------------------------------------------------- loop
async function loadFull() {
  const r = await fetch('/api/state');
  const full = await r.json();
  const first = S.scenario === null;
  S.scenario = full.scenario;
  buildTerrain(full.terrain);
  S.layoutKey = '';
  S.drillholesKey = '';
  S.clicksKey = '';
  S.pendingKey = '';
  lastPitLakeKey = '';
  S.pinnedInspect = null;
  renderInspector(null, false);
  if (full.stats && typeof full.stats.cutoff_grade_gt === 'number') {
    S.cutoffGrade = full.stats.cutoff_grade_gt;
  }
  if (full.agent) {
    const badge = $('agent-badge');
    if (badge) {
      badge.textContent = `AI: ${full.agent.label || full.agent.provider}`;
      badge.title = full.agent.detail || '';
      badge.classList.toggle('ready', Boolean(full.agent.ready));
      badge.classList.toggle('warn', !full.agent.ready);
    }
  }
  updateBlueprintVisuals(full.blueprint);
  updateLayout(full.layout);
  updateClicks(full.clicks);
  updatePending(full.pending);
  for (const fx of S.blastEffects) removeGroup(fx.group);
  S.blastEffects = [];
  clearEquipment();
  setTargets(full);
  updateHud(full);
  S.simTime = full.time;
  S.sub.lastPitRemoved = Number(full.stats?.pit_removed_bank_m3 || 0);
  // Reset spoiler mode on scenario reset so every new deposit starts drill-first
  S.sub.source = 'drilled';
  const chkSpoiler = $('chk-sub-spoiler');
  if (chkSpoiler) chkSpoiler.checked = false;
  if (S.sub.open) {
    fetchSubsurfaceOrebody({ preserveCutoff: false });
  }
  if (first) {
    // Frame built pits/dumps, or the centre of the terrain on a bare start.
    const rects = [...(full.layout.pits || []), ...(full.layout.dumps || [])].map((o) => o.rect);
    let cx, cy;
    if (rects.length) {
      cx = rects.reduce((acc, [x, , w]) => acc + x + w / 2, 0) / rects.length;
      cy = rects.reduce((acc, [, y, , l]) => acc + y + l / 2, 0) / rects.length;
    } else {
      cx = (S.nx * S.cell) / 2;
      cy = (S.ny * S.cell) / 2;
    }
    controls.target.set(cx, 0, -cy);
    camera.position.set(cx - 60, 190, -cy + 230);
    controls.update();
  }
}

let lastPoll = performance.now();
let pollTimer = null;
let pollInFlight = false;
let pollQueued = false;

function schedulePoll(delay) {
  if (pollTimer !== null) clearTimeout(pollTimer);
  pollTimer = setTimeout(poll, delay);
}

function pollNow() {
  if (pollInFlight) {
    pollQueued = true;
    return Promise.resolve();
  }
  if (pollTimer !== null) {
    clearTimeout(pollTimer);
    pollTimer = null;
  }
  return poll(true);
}

document.addEventListener('visibilitychange', () => {
  if (document.hidden) {
    if (pollTimer !== null) { clearTimeout(pollTimer); pollTimer = null; }
  } else {
    lastPoll = performance.now();
    pollNow();
  }
});

async function poll(force = false) {
  pollTimer = null;
  if (document.hidden && !force) return;
  if (pollInFlight) {
    pollQueued = true;
    return;
  }
  pollInFlight = true;
  const now = performance.now();
  const realDt = (now - lastPoll) / 1000;
  lastPoll = now;
  try {
    const state = await post('/api/tick', { real_dt: realDt });
    if (state.scenario !== S.scenario) {
      await loadFull();
    } else {
      if (state.stats && typeof state.stats.cutoff_grade_gt === 'number') {
        S.cutoffGrade = state.stats.cutoff_grade_gt;
      }
      // Update HUD & clock first so header day counter never stalls on scene-diff work
      S.lastSimDt = Math.max(0, Number(state.time ?? 0) - Number(S.simTime ?? state.time ?? 0));
      updateHud(state);
      S.simTime = state.time;
      try {
        applyTerrainDiff(state.terrain_diff, state.last_blast_pattern || null);
        updateBlueprintVisuals(state.blueprint);
        updateLayout(state.layout);
        updateClicks(state.clicks);
        updatePending(state.pending);
        setTargets(state);
      } catch (sceneErr) {
        console.warn('Scene update error:', sceneErr);
      }
      if (S.sub.open) {
        const dhCount = Array.isArray(state.layout?.drillholes) ? state.layout.drillholes.length : 0;
        const pitRem = Number(state.stats?.pit_removed_bank_m3 || 0);
        if (S.sub.source === 'drilled' && dhCount !== S.sub.lastDrillCount) {
          fetchSubsurfaceOrebody({ preserveCutoff: true });
        } else if (!S.sub.includeMined && Math.abs(pitRem - S.sub.lastPitRemoved) >= 5000) {
          S.sub.lastPitRemoved = pitRem;
          fetchSubsurfaceOrebody({ preserveCutoff: true });
        } else if (S.sub.source === 'true' && S.sub.showTraces && dhCount !== S.sub.lastDrillCount) {
          S.sub.lastDrillCount = dhCount;
          rebuildSubsurfaceMeshes();
        }
      }
    }
  } catch (e) {
    console.warn(e);
  } finally {
    pollInFlight = false;
  }
  if (!document.hidden) {
    if (pollQueued) {
      pollQueued = false;
      schedulePoll(0);
    } else {
      schedulePoll(S.running ? POLL_MS : IDLE_POLL_MS);
    }
  }
}

const _yAxis = new THREE.Vector3(0, 1, 0);
const _tmpBed = new THREE.Vector3();
const _tmpBucketW = new THREE.Vector3();

function updateExcavatorAnimation(ex, dt, f) {
  const u = ex.obj.userData;
  const { upper, boomPivot, stickPivot, bucketPivot, bucketLoad, dumpStream, streamChunks } = u;
  const loading = Boolean(ex.target && ex.target.state === 'loading');

  // Find the truck currently assigned to THIS excavator so the bucket aims right into its bed
  let loadTruck = null;
  const exTruckId = ex.target && ex.target.truck_id;
  const exSlot = ex.target && ex.target.slot != null ? Number(ex.target.slot) : (Number(ex.id ?? 1) - 1);
  if (exTruckId != null && S.trucks.has(exTruckId)) {
    loadTruck = S.trucks.get(exTruckId);
  }
  if (!loadTruck) {
    for (const tr of S.trucks.values()) {
      if (tr.target && tr.target.state === 'load' && Number(tr.target.excavator_slot ?? 0) === exSlot) {
        loadTruck = tr; break;
      }
    }
  }
  if (!loadTruck) {
    for (const tr of S.trucks.values()) {
      if (tr.target && tr.target.state === 'spot' && Number(tr.target.excavator_slot ?? 0) === exSlot) {
        loadTruck = tr; break;
      }
    }
  }

  // Compute truck bed position in excavator-local space
  let yawDump = 0;
  let dumpR = 9.9;
  let dumpY = 6.2;
  let loadMat = WASTE_LOAD;
  if (loadTruck) {
    _tmpBed.set(-1.3, 4.4, 0)
      .applyAxisAngle(_yAxis, loadTruck.obj.rotation.y)
      .add(loadTruck.obj.position);
    const bedLocal = _tmpBed.clone().sub(ex.obj.position).applyAxisAngle(_yAxis, -ex.obj.rotation.y);
    yawDump = Math.atan2(-bedLocal.z, bedLocal.x);
    dumpR = Math.min(13.8, Math.max(5.5, Math.hypot(bedLocal.x, bedLocal.z)));
    dumpY = Math.min(9.5, Math.max(4.5, bedLocal.y + 1.9));
    loadMat = loadTruck.target.material === 'ore'
      ? ORE_LOAD
      : (loadTruck.target.material === 'paf' ? PAF_LOAD : WASTE_LOAD);
  }

  // Pick a dig-face angle (~105° away from truck) pointing toward the interior of the pit
  let yawDig = yawDump + 1.85;
  const activePit = (S.lastLayout?.pits || [])[0];
  if (activePit) {
    const [px, py, pw, pl] = activePit.rect;
    const pitCenter = toV(px + pw * 0.5, py + pl * 0.5, ex.target ? ex.target.z : 100);
    const pitLocal = pitCenter.sub(ex.obj.position).applyAxisAngle(_yAxis, -ex.obj.rotation.y);
    const yawPit = Math.atan2(-pitLocal.z, pitLocal.x);
    const candA = yawDump + 1.85;
    const candB = yawDump - 1.85;
    const dA = Math.abs(Math.atan2(Math.sin(candA - yawPit), Math.cos(candA - yawPit)));
    const dB = Math.abs(Math.atan2(Math.sin(candB - yawPit), Math.cos(candB - yawPit)));
    yawDig = dA <= dB ? candA : candB;
  }

  // Smooth pass phase: syncs with simTime at normal speeds, caps visual RPM at high speeds (e.g. 3600x)
  if (loading && S.running) {
    const dSim = u.lastSimTime == null ? 0 : Math.max(0, S.simTime - u.lastSimTime);
    const step = dSim > 0 ? Math.min(dSim / Math.max(5, S.passTime), dt * 1.4) : dt * 0.45;
    u.animPhase = (u.animPhase + step) % 1;
  }
  u.lastSimTime = S.simTime;

  const smooth = (t) => t * t * (3 - 2 * t);
  const lerp = (a, b, t) => a + (b - a) * t;

  let goalYaw = yawDig;
  let goalR = 8.6;
  let goalY = 4.2;
  let goalBucketPitch = 0.25; // world pitch: +0.65 holds load up, -1.15 tips open downward
  let loadVis = false;
  let loadScale = 1.0;
  let dumping = false;
  let dumpFrac = 0;

  if (loading && loadTruck) {
    const p = u.animPhase;
    if (p < 0.28) {
      // 1. Dig at pit face: drag bucket inward through muckpile and curl upward to scoop
      const k = smooth(p / 0.28);
      goalYaw = yawDig;
      goalR = lerp(11.0, 7.6, k);
      goalY = lerp(2.0, 2.3, k);
      goalBucketPitch = lerp(-0.45, 0.65, k);
      loadVis = k > 0.25;
      loadScale = Math.min(1, Math.max(0.15, (k - 0.2) / 0.75));
    } else if (p < 0.52) {
      // 2. Lift clear of truck sideboards and slew loaded bucket directly over truck bed
      const k = smooth((p - 0.28) / 0.24);
      goalYaw = angleLerp(yawDig, yawDump, k);
      goalR = lerp(7.6, dumpR, k);
      goalY = lerp(2.3, dumpY, Math.min(1, k * 1.45)) + Math.sin(k * Math.PI) * 1.1;
      goalBucketPitch = 0.65;
      loadVis = true;
      loadScale = 1.0;
    } else if (p < 0.72) {
      // 3. Hold directly over truck bed and tip bucket downward to dump payload into bed
      const k = smooth((p - 0.52) / 0.20);
      goalYaw = yawDump;
      goalR = dumpR;
      goalY = dumpY;
      goalBucketPitch = lerp(0.65, -1.15, k);
      loadVis = k < 0.75;
      loadScale = Math.max(0.05, 1.0 - k / 0.75);
      dumping = k > 0.12 && k < 0.85;
      dumpFrac = k;
    } else {
      // 4. Swing empty bucket back to the dig face
      const k = smooth((p - 0.72) / 0.28);
      goalYaw = angleLerp(yawDump, yawDig, k);
      goalR = lerp(dumpR, 11.0, k);
      goalY = lerp(dumpY, 2.0, k) + Math.sin(k * Math.PI) * 0.9;
      goalBucketPitch = lerp(-1.15, -0.45, k);
      loadVis = false;
    }
  } else if (loadTruck) {
    // Spotting: hold bucket ready near dig face, facing truck slightly
    goalYaw = angleLerp(yawDig, yawDump, 0.35);
    goalR = 8.4;
    goalY = 4.6;
    goalBucketPitch = 0.2;
  }

  const ik = solveExcavatorIK(goalR, goalY);
  const goalBucketLocal = goalBucketPitch - (ik.boomAngle + ik.stickAngle);
  const armF = Math.min(1, 1 - Math.exp(-dt * 14));
  upper.rotation.y = angleLerp(upper.rotation.y, goalYaw, armF);
  boomPivot.rotation.z += (ik.boomAngle - boomPivot.rotation.z) * armF;
  stickPivot.rotation.z += (ik.stickAngle - stickPivot.rotation.z) * armF;
  bucketPivot.rotation.z += (goalBucketLocal - bucketPivot.rotation.z) * armF;

  bucketLoad.visible = loadVis;
  if (loadVis) {
    bucketLoad.material = loadMat;
    bucketLoad.scale.set(1, loadScale, 1);
  }

  dumpStream.visible = dumping;
  if (dumping) {
    bucketPivot.getWorldPosition(_tmpBucketW);
    const localTip = _tmpBucketW.sub(ex.obj.position).applyAxisAngle(_yAxis, -ex.obj.rotation.y);
    dumpStream.position.set(localTip.x, localTip.y - 0.9, localTip.z);
    for (let i = 0; i < streamChunks.length; i++) {
      const ch = streamChunks[i];
      ch.material = loadMat;
      const drop = ((dumpFrac * 2.4 + i * 0.25) % 1.0) * 2.3;
      ch.position.y = -drop;
    }
  }
}

function updateTruckDumpAnimation(tr, dt) {
  const u = tr.obj.userData;
  const t = tr.target;
  if (!u.bedPivot || !t) return;
  const isDumping = t.state === 'dump';
  const targetAngle = isDumping ? 0.72 : 0.0;
  const rate = Math.min(1, 1 - Math.exp(-dt * 4.5));
  u.bedAngle += (targetAngle - u.bedAngle) * rate;
  u.bedPivot.rotation.z = u.bedAngle;

  // Extend telescopic hydraulic cylinders underneath the raised bed
  const raised = u.bedAngle > 0.04;
  for (const c of (u.cyls || [])) {
    c.visible = raised;
    if (raised) {
      const h = 1.0 + u.bedAngle * 4.4;
      c.scale.set(1, h, 1);
      c.position.y = 1.9 + h * 0.45;
      c.rotation.z = -u.bedAngle * 0.25;
    }
  }

  // Cascade falling ore/waste/PAF chunks out the tailgate while bed is tipped
  const pouring = isDumping && u.bedAngle > 0.35;
  if (u.dumpStream) {
    u.dumpStream.visible = pouring;
    if (pouring) {
      u.dumpPhase = (u.dumpPhase + dt * 2.2) % 1.0;
      const matL = t.material === 'ore'
        ? ORE_LOAD
        : (t.material === 'paf' ? PAF_LOAD : (t.material === 'topsoil' ? TOPSOIL_LOAD : WASTE_LOAD));
      for (let i = 0; i < u.streamChunks.length; i++) {
        const ch = u.streamChunks[i];
        ch.material = matL;
        const p = (u.dumpPhase + i / u.streamChunks.length) % 1.0;
        ch.position.x = -0.25 - p * 1.8;
        ch.position.y = -p * 2.3;
      }
      if (u.load) {
        u.load.visible = true;
        u.load.material = matL;
        u.load.scale.y = Math.max(0.15, 1.0 - (u.bedAngle / 0.72) * 0.75);
      }
    } else if (u.load) {
      u.load.scale.y = 1.0;
    }
  }
}

function updateDozersAnimation(dt) {
  if (!S.dozers.length || !S.heights) return;
  const smooth = (t) => t * t * (3 - 2 * t);
  for (const dz of S.dozers) {
    const active = S.running && dz.hasMaterial;
    if (active) {
      const prev = dz.state.phase;
      dz.state.phase = (dz.state.phase + dt * 0.125) % 1.0;
      if (dz.state.phase < prev) {
        dz.state.slot = (dz.state.slot + 1) % 3;
      }
    }
    const p = dz.state.phase;
    const laneOffset = active ? ((dz.state.slot - 1) * 5.2) : (dz.parkLat ?? 7.0); // parked cleanly on deck shoulder when idle
    let along = active ? 0.5 : 0.0;
    let bladeLift = 0.25;
    let wedgeVis = false;
    let wedgeScale = 0.5;
    if (active) {
      if (p < 0.14) {
        // Position behind freshly tipped muckpile & lower blade
        const k = smooth(p / 0.14);
        along = k * 2.0;
        bladeLift = 0.25 * (1 - k);
        wedgeVis = k > 0.5;
        wedgeScale = 0.4 + k * 0.4;
      } else if (p < 0.58) {
        // Push tipped material forward across the dump deck toward the advancing face
        const k = smooth((p - 0.14) / 0.44);
        along = 2.0 + k * dz.pushDist;
        bladeLift = -0.05;
        wedgeVis = true;
        wedgeScale = 0.8 + Math.sin(k * Math.PI) * 0.45;
      } else if (p < 0.70) {
        // Crest spread & lift blade
        const k = smooth((p - 0.58) / 0.12);
        along = 2.0 + dz.pushDist + k * 1.2;
        bladeLift = -0.05 + k * 0.45;
        wedgeVis = k < 0.7;
        wedgeScale = Math.max(0.15, 0.8 * (1 - k));
      } else {
        // Reverse back to tipping zone (keeping forward heading)
        const k = smooth((p - 0.70) / 0.30);
        along = (3.2 + dz.pushDist) * (1 - k);
        bladeLift = 0.35;
        wedgeVis = false;
      }
    }
    const wx = dz.edgeX + dz.ux * along + dz.lx * laneOffset;
    const wy = dz.edgeY + dz.uy * along + dz.ly * laneOffset;
    const wz = heightAt(wx, wy);
    const wzAhead = heightAt(wx + dz.ux * 2.2, wy + dz.uy * 2.2);
    const trackPitch = Math.max(-0.24, Math.min(0.24, Math.atan2(wzAhead - wz, 2.2)));
    dz.obj.position.copy(toV(wx, wy, wz));
    dz.obj.rotation.set(0, Math.atan2(dz.uy, dz.ux), trackPitch);
    dz.bladePivot.rotation.z = bladeLift;
    dz.wedge.visible = wedgeVis;
    if (wedgeVis) dz.wedge.scale.set(0.75 * wedgeScale, wedgeScale, 1.8 * Math.min(1.15, wedgeScale));
    // Pulse tipping mound subtly as the dozer pushes it out
    if (dz.mound && active) {
      const ms = p < 0.58 ? (1.05 - 0.35 * smooth(Math.max(0, p - 0.14) / 0.44)) : (0.7 + 0.35 * smooth((p - 0.58) / 0.42));
      dz.mound.scale.set(ms, ms, ms);
    }
  }
}

function updateLoadersAnimation(dt) {
  if (!S.loaders.length || !S.heights) return;
  const smooth = (t) => t * t * (3 - 2 * t);
  const lerp = (a, b, t) => a + (b - a) * t;
  const activeGlobal = S.running && S.plantRunning;
  for (const ld of S.loaders) {
    const active = activeGlobal && ld.hasOre;
    if (active) {
      ld.state.phase = (ld.state.phase + dt * 0.145) % 1.0;
    }
    const p = ld.state.phase;
    // Two ground-level stations between reclaim hopper (hx, hy) and sloped ore toe along (sx, sy):
    // dump stance at hopper: d = 6.2 m facing hopper (-sx, -sy)
    // scoop stance at ore toe: d = 11.2 m facing ore toe (+sx, +sy)
    const yawToPile = Math.atan2(-ld.sy, ld.sx);
    const yawToHopper = Math.atan2(ld.sy, -ld.sx);
    let dist = 7.6;
    let yaw = yawToHopper;
    let boomAngle = 0.05;
    let bucketAngle = 0.1;
    let loadVis = false;
    let loadScale = 1.0;
    let pouring = false;
    let hopLevel = 0.55;

    if (active) {
      if (p < 0.28) {
        // 1. Drive into ground-level ore toe pile & scoop full bucket
        const k = smooth(p / 0.28);
        dist = lerp(8.4, 11.4, k);
        yaw = yawToPile;
        boomAngle = lerp(-0.35, -0.22, k);
        bucketAngle = lerp(-0.15, 0.55, k);
        loadVis = k > 0.35;
        loadScale = Math.min(1, Math.max(0.2, (k - 0.3) / 0.7));
        hopLevel = lerp(0.85, 0.45, k);
      } else if (p < 0.54) {
        // 2. Back out, pivot toward hopper & lift loaded boom clear of grizzly grate
        const k = smooth((p - 0.28) / 0.26);
        dist = lerp(11.4, 6.4, k);
        yaw = angleLerp(yawToPile, yawToHopper, Math.min(1, k * 1.35));
        boomAngle = lerp(-0.22, 0.72, k);
        bucketAngle = lerp(0.55, 0.15, k);
        loadVis = true;
        loadScale = 1.0;
        hopLevel = lerp(0.45, 0.30, k);
      } else if (p < 0.74) {
        // 3. Tip bucket downward and pour ore into the reclaim hopper grizzly
        const k = smooth((p - 0.54) / 0.20);
        dist = 6.4;
        yaw = yawToHopper;
        boomAngle = 0.72;
        bucketAngle = lerp(0.15, -1.15, k);
        loadVis = k < 0.78;
        loadScale = Math.max(0.05, 1.0 - k / 0.78);
        pouring = k > 0.12 && k < 0.85;
        hopLevel = lerp(0.30, 0.95, k);
      } else {
        // 4. Back away from hopper, turn back to toe pile & lower boom
        const k = smooth((p - 0.74) / 0.26);
        dist = lerp(6.4, 8.4, k);
        yaw = angleLerp(yawToHopper, yawToPile, k);
        boomAngle = lerp(0.72, -0.35, k);
        bucketAngle = lerp(-1.15, -0.15, k);
        loadVis = false;
        hopLevel = lerp(0.95, 0.85, k);
      }
    } else {
      // Standby parked neatly on the ground-level reclaim apron facing the hopper
      dist = 7.8;
      yaw = yawToHopper;
      boomAngle = -0.18;
      bucketAngle = 0.15;
      hopLevel = ld.hasOre ? 0.55 : 0.12;
    }

    const lx = ld.hx + ld.sx * dist;
    const ly = ld.hy + ld.sy * dist;
    // Stay strictly at natural ground apron elevation (never jump up onto a vertical stockpile cliff)
    const lz = ld.hz != null ? ld.hz : heightAt(lx, ly);
    ld.obj.position.copy(toV(lx, ly, lz));
    ld.obj.rotation.y = yaw;
    ld.boomPivot.rotation.z = boomAngle;
    ld.bucketPivot.rotation.z = bucketAngle;
    ld.bucketLoad.visible = loadVis;
    if (loadVis) ld.bucketLoad.scale.set(1, loadScale, 1);

    // Animate falling ore stream into hopper
    ld.pourStream.visible = pouring;
    if (pouring) {
      ld.pourStream.position.set(5.4, 5.2, 0);
      for (let i = 0; i < ld.pourChunks.length; i++) {
        const ch = ld.pourChunks[i];
        const drop = ((p * 12 + i / ld.pourChunks.length) % 1.0) * 2.2;
        ch.position.y = -drop;
      }
    }

    // Update visible ore fill inside the reclaim hopper
    if (ld.hopOre) {
      ld.hopOre.visible = ld.hasOre;
      ld.hopOre.scale.y = Math.max(0.15, hopLevel);
      ld.hopOre.position.y = 3.4 + hopLevel * 0.9;
    }
  }
}

function updateTopsoilCrewAnimation(dt, f) {
  if (!S.heights) return;
  const smooth = (t) => t * t * (3 - 2 * t);
  // 1. Topsoil bulldozers pushing organic soil strips
  for (const dz of S.topsoilDozers.values()) {
    const t = dz.target;
    if (!t) continue;
    const goal = toV(t.x, t.y, t.z);
    clampAboveGround(goal, 0.15);
    if (dz.obj.position.distanceTo(goal) > 35 || !dz.obj.userData.placed) {
      dz.obj.position.copy(goal);
      dz.obj.rotation.y = t.heading;
      dz.obj.userData.placed = true;
    } else {
      dz.obj.position.lerp(goal, f);
      dz.obj.rotation.y = angleLerp(dz.obj.rotation.y, t.heading, f);
    }
    clampAboveGround(dz.obj.position, 0.15);
    const pushing = Boolean(t.pushing) && S.running;
    dz.bladePivot.rotation.z = pushing ? -0.06 : 0.32;
    dz.wedge.visible = pushing;
    dz.wedge.scale.set(0.75, pushing ? 1.05 : 0.4, 1.85);
  }

  // 2. Topsoil front-end wheel loader scooping & tipping into topsoil haul trucks
  if (S.topsoilLoader && S.topsoilLoader.target) {
    const ld = S.topsoilLoader;
    const t = ld.target;
    const goal = toV(t.x, t.y, t.z);
    clampAboveGround(goal, 0.15);
    if (ld.obj.position.distanceTo(goal) > 35 || !ld.obj.userData.placed) {
      ld.obj.position.copy(goal);
      ld.obj.rotation.y = t.heading;
      ld.obj.userData.placed = true;
    } else {
      ld.obj.position.lerp(goal, f);
      ld.obj.rotation.y = angleLerp(ld.obj.rotation.y, t.heading, f);
    }
    clampAboveGround(ld.obj.position, 0.15);
    const st = t.state || 'idle';
    let boomAngle = 0.08, bucketAngle = 0.15, showLoad = Boolean(t.has_load), pouring = false;
    if (st === 'approach_pile') {
      boomAngle = -0.26;
      bucketAngle = 0.18;
      showLoad = false;
    } else if (st === 'scoop') {
      ld.phase = (ld.phase + dt * 1.2) % 1.0;
      boomAngle = -0.28 + Math.sin(ld.phase * Math.PI) * 0.15;
      bucketAngle = -0.35;
      showLoad = true;
    } else if (st === 'carry_to_truck') {
      boomAngle = 0.58;
      bucketAngle = -0.55;
      showLoad = true;
    } else if (st === 'dump_truck') {
      ld.phase = (ld.phase + dt * 2.5) % 1.0;
      boomAngle = 0.68;
      bucketAngle = 0.78;
      showLoad = true;
      pouring = S.running;
    } else if (st === 'return_pile') {
      boomAngle = 0.05;
      bucketAngle = 0.15;
      showLoad = false;
    }
    ld.boomPivot.rotation.z = boomAngle;
    ld.bucketPivot.rotation.z = bucketAngle;
    ld.bucketLoad.visible = showLoad;
    ld.pourStream.visible = pouring;
    if (pouring) {
      const tip = new THREE.Vector3(1.5, -0.3, 0);
      ld.bucketPivot.localToWorld(tip);
      ld.obj.worldToLocal(tip);
      ld.pourStream.position.copy(tip);
      for (let i = 0; i < ld.pourChunks.length; i++) {
        const cp = (ld.phase + i / ld.pourChunks.length) % 1.0;
        ld.pourChunks[i].position.y = -cp * 2.4;
      }
    }
  }

  // 3. Topsoil haul trucks driving Pit <-> Topsoil Pile
  for (const tr of S.topsoilTrucks.values()) {
    moveToward(tr, f, true);
    updateTruckDumpAnimation(tr, dt);
  }
}

function updateLivingMineDetails(dt) {
  if (!S.heights) return;
  S.animClock += dt;

  // 1. Pulsing amber safety beacons across all fleet equipment
  BEACON_MAT.emissiveIntensity = S.running
    ? (0.55 + 1.55 * (0.5 + 0.5 * Math.sin(S.animClock * 11.0)))
    : 0.35;

  // 2. Subtle trailing haul-road dust puffs behind moving haul trucks
  for (const tr of S.trucks.values()) {
    const puffs = tr.obj.userData.dustPuffs;
    if (!puffs) continue;
    const st = tr.target?.state;
    const moving = S.running && (st === 'haul' || st === 'return' || st === 'ramp_up' || st === 'ramp_down');
    for (let i = 0; i < puffs.length; i++) {
      const p = puffs[i];
      p.mesh.visible = moving;
      if (!moving) continue;
      const age = (S.animClock * 0.85 + p.offset) % 1.0;
      p.mesh.position.set(-5.2 - age * 7.5, 0.9 + age * 2.4, ((i % 2) - 0.5) * 2.4);
      const sc = 0.65 + age * 1.65;
      p.mesh.scale.set(sc, sc * 0.72, sc);
      p.mesh.material.opacity = Math.max(0.0, 0.32 * (1.0 - age));
    }
  }

  // 3. Patrolling haul-road dust-suppression Water Truck (WT1)
  if (S.waterTruck) {
    const wt = S.waterTruck;
    if (S.running) {
      const speedMps = 7.5; // gentle realistic 27 km/h water cart patrol
      wt.phase += (dt * speedMps / Math.max(10, wt.totalLen)) * wt.dir;
      if (wt.phase >= 0.94) { wt.phase = 0.94; wt.dir = -1; }
      if (wt.phase <= 0.06) { wt.phase = 0.06; wt.dir = 1; }
    }
    const dist = wt.phase * wt.totalLen;
    let segIdx = 0;
    while (segIdx < wt.cum.length - 2 && wt.cum[segIdx + 1] < dist) segIdx++;
    const segLen = Math.max(0.1, wt.cum[segIdx + 1] - wt.cum[segIdx]);
    const frac = Math.max(0, Math.min(1, (dist - wt.cum[segIdx]) / segLen));
    const [x0, y0] = wt.pts[segIdx], [x1, y1] = wt.pts[segIdx + 1];
    const ux = (x1 - x0) / segLen * wt.dir;
    const uy = (y1 - y0) / segLen * wt.dir;
    // Slight lane offset so WT1 stays neatly on the shoulder side of the 12 m road
    const wx = x0 + (x1 - x0) * frac + (-uy) * 2.4;
    const wy = y0 + (y1 - y0) * frac + ux * 2.4;
    const wz = heightAt(wx, wy);
    wt.obj.position.copy(toV(wx, wy, wz + 0.16));
    wt.obj.rotation.y = Math.atan2(uy, ux);
    wt.sprayFan.visible = S.running;
    if (S.running) {
      const pulse = 0.92 + 0.14 * Math.sin(S.animClock * 9.0);
      wt.sprayFan.scale.set(pulse, 1.0, pulse);
    }
  }

  // 4. Rotary Blast-Hole Drill Rig (DR1) stepping across unblasted pit bench (hidden during topsoil pre-strip or blast!)
  if (S.drillRig) {
    const dr = S.drillRig;
    const pitDone = Number(S.lastStats?.pit_progress ?? 0) >= 0.98;
    const hideForBlast = S.blastEffects.length > 0 || pitDone || S.topsoilOpsActive;
    dr.obj.visible = !hideForBlast;
    if (!hideForBlast) {
      if (S.running) {
        dr.phase += dt * 0.14;
        if (dr.phase >= 1.0) {
          dr.phase = 0;
          if (dr.collarCones?.[dr.holeIdx]) {
            const [chx, chy] = dr.holes[dr.holeIdx];
            dr.collarCones[dr.holeIdx].position.copy(toV(chx, chy, heightAt(chx, chy) + 0.42));
            dr.collarCones[dr.holeIdx].visible = true;
          }
          dr.holeIdx = (dr.holeIdx + 1) % dr.holes.length;
        }
      }
      const [hx, hy] = dr.holes[dr.holeIdx];
      const hz = heightAt(hx, hy);
      dr.obj.position.copy(toV(hx, hy, hz + 0.15));
      dr.obj.rotation.y = (dr.holeIdx % 2) ? Math.PI * 0.5 : 0;
      const drilling = S.running && dr.phase < 0.82;
      if (drilling) {
        dr.drillRod.rotation.y += dt * 10.0;
        const depthFrac = Math.min(1, dr.phase / 0.82);
        dr.rotaryHead.position.y = 11.2 - depthFrac * 7.8;
        dr.collarDust.visible = true;
        const dSc = 0.85 + 0.35 * Math.sin(S.animClock * 14.0);
        dr.collarDust.scale.set(dSc, 1.0, dSc);
      } else {
        dr.rotaryHead.position.y = 11.2;
        dr.collarDust.visible = false;
      }
    }
  }

  // 5. Living Processing Plant (agitators + stack steam) & TSF (slurry discharge + pond ripple)
  const plantActive = Boolean(S.running && S.plantRunning);
  for (const ag of S.plantAgitators) {
    if (plantActive) ag.obj.rotation.y += dt * ag.speed;
  }
  for (const vp of S.plantVapors) {
    vp.mesh.visible = plantActive;
    if (!plantActive) continue;
    vp.phase = (vp.phase + dt * 0.28) % 1.0;
    const a = vp.phase;
    vp.mesh.position.set(vp.base.x + a * 5.5, vp.base.y + a * 12.0, vp.base.z - a * 3.0);
    const sc = 0.7 + a * 2.2;
    vp.mesh.scale.set(sc, sc * 0.85, sc);
    vp.mesh.material.opacity = Math.max(0, 0.38 * (1.0 - a));
  }
  for (const sp of S.tsfSpigots) {
    sp.mesh.visible = plantActive;
    if (!plantActive) continue;
    const sc = 0.88 + 0.16 * Math.sin(S.animClock * 8.0);
    sp.mesh.scale.set(sc, 1.0, sc);
  }
  for (const pn of S.tsfPonds) {
    pn.mesh.position.y = pn.baseY + Math.sin(S.animClock * 2.2) * 0.08;
  }
  // Gentle continuous water shimmer across all water ponds, pit sumps & TSF decant pools (zero extra draw calls)
  if (TEX.water) {
    TEX.water.offset.x = (TEX.water.offset.x + dt * 0.045) % 1.0;
    TEX.water.offset.y = (TEX.water.offset.y + dt * 0.028) % 1.0;
  }
  // Smooth slewing tower cranes on active Staged Construction sites
  for (const rig of S.constructionRigs) {
    rig.pivot.rotation.y = Math.sin(S.animClock * 0.55 + rig.phase) * 0.95;
  }

  // 6. Animated directional flow pulses along Slurry/Reclaim Pipes, Water Pipes & Channels + Pump Station status beacons
  for (const fp of S.flowPulses) {
    const active = S.running && (!fp.requirePlant || S.plantRunning);
    fp.mesh.visible = active;
    if (!active) continue;
    fp.phase = (fp.phase + dt * fp.speed) % 1.0;
    fp.mesh.position.lerpVectors(fp.p1, fp.p2, fp.phase);
  }
  for (const pb of S.pumpBeacons) {
    const active = S.running;
    pb.mat.color.setHex(active ? 0x34d399 : 0xf59e0b);
    pb.mat.emissive.setHex(active ? 0x10b981 : 0xd97706);
    pb.mat.emissiveIntensity = active
      ? (0.55 + 1.25 * (0.5 + 0.5 * Math.sin(S.animClock * 8.0)))
      : 0.25;
  }
}

let lastFrame = performance.now();
// Phase 13A: Lightweight 3D storm atmosphere (overcast sky tint + falling rain curtain)
const _skyDry = new THREE.Color(0xc2d8ea);
const _fogDry = new THREE.Color(0xc6dbea);
const _skyStorm = new THREE.Color(0x52657a);
const _fogStorm = new THREE.Color(0x5d7085);
let _stormMix = 0;
let _rainLines = null;
let _rainDrops = null;

function ensureRainCurtain() {
  if (_rainLines) return;
  const count = 220;
  const pos = new Float32Array(count * 6);
  const drops = [];
  for (let i = 0; i < count; i++) {
    const x = 20 + Math.random() * 440;
    const z = -(20 + Math.random() * 340);
    const y = 8 + Math.random() * 140;
    const spd = 75 + Math.random() * 45;
    drops.push({ x, y, z, spd });
    const k = i * 6;
    pos[k] = x; pos[k + 1] = y; pos[k + 2] = z;
    pos[k + 3] = x - 1.2; pos[k + 4] = y - 6.5; pos[k + 5] = z;
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  const mat = new THREE.LineBasicMaterial({ color: 0xcbe5ff, transparent: true, opacity: 0.42 });
  _rainLines = new THREE.LineSegments(geo, mat);
  _rainLines.visible = false;
  scene.add(_rainLines);
  _rainDrops = drops;
}

function updateStormAtmosphere(dt) {
  const clim = S.lastWaterNetwork?.climate;
  const stormOn = Boolean(clim?.storm_active || Number(clim?.eff_rain_mm_day ?? 0) > 25);
  const target = stormOn ? 1.0 : 0.0;
  if (Math.abs(_stormMix - target) > 0.005) {
    _stormMix += (target - _stormMix) * Math.min(1, dt * 2.5);
    scene.background.copy(_skyDry).lerp(_skyStorm, _stormMix);
    scene.fog.color.copy(_fogDry).lerp(_fogStorm, _stormMix);
  }
  if (stormOn) {
    ensureRainCurtain();
    _rainLines.visible = true;
    const arr = _rainLines.geometry.attributes.position.array;
    for (let i = 0; i < _rainDrops.length; i++) {
      const d = _rainDrops[i];
      d.y -= d.spd * dt;
      if (d.y < -15) {
        d.y = 125 + Math.random() * 35;
        d.x = 20 + Math.random() * 440;
        d.z = -(20 + Math.random() * 340);
      }
      const k = i * 6;
      arr[k] = d.x; arr[k + 1] = d.y; arr[k + 2] = d.z;
      arr[k + 3] = d.x - 1.4; arr[k + 4] = d.y - 7.0; arr[k + 5] = d.z;
    }
    _rainLines.geometry.attributes.position.needsUpdate = true;
  } else if (_rainLines) {
    _rainLines.visible = false;
  }
}

const _perfBuf = { updateMs: new Float32Array(90), workMs: new Float32Array(90), deltaMs: new Float32Array(90), idx: 0, count: 0 };

function animate() {
  const now = performance.now();
  const deltaMs = now - lastFrame;
  const dt = Math.min(deltaMs / 1000, 0.1);
  lastFrame = now;
  // Smooth interruptible camera glide (2D Blueprint <-> 3D Operations auto-framing)
  if (_camGlide) {
    const u = Math.min(1, (now - _camGlide.t0) / _camGlide.durMs);
    const e = 1 - Math.pow(1 - u, 3);
    controls.target.lerpVectors(_camGlide.tStart, _camGlide.tEnd, e);
    camera.position.lerpVectors(_camGlide.pStart, _camGlide.pEnd, e);
    if (u >= 1) _camGlide = null;
  }
  const f = 1 - Math.exp(-dt * 8);
  for (const tr of S.trucks.values()) {
    moveToward(tr, f, true);
    updateTruckDumpAnimation(tr, dt);
  }
  for (const ex of S.excavators.values()) {
    moveToward(ex, f, false);
    updateExcavatorAnimation(ex, dt, f);
  }
  updateDozersAnimation(dt);
  updateLoadersAnimation(dt);
  updateTopsoilCrewAnimation(dt, f);
  updateLivingMineDetails(dt);
  if (S.conveyorBelts.length) {
    const beltSpeed = S.running && S.plantRunning ? 0.35 : 0.0;
    for (const belt of S.conveyorBelts) {
      for (const l of belt.lumps) {
        l.phase = (l.phase + dt * beltSpeed) % 1.0;
        l.mesh.position.lerpVectors(belt.p1, belt.p2, l.phase);
        l.mesh.position.y += 0.52;
        l.mesh.visible = Boolean(S.plantRunning);
      }
    }
  }
  if (S.blastEffects.length) updateBlastEffects(dt);
  updateStormAtmosphere(dt);
  controls.update();
  const updateMs = performance.now() - now;
  renderer.render(scene, camera);
  labelRenderer.render(scene, camera);
  const workMs = performance.now() - now;
  _perfBuf.updateMs[_perfBuf.idx] = updateMs;
  _perfBuf.workMs[_perfBuf.idx] = workMs;
  _perfBuf.deltaMs[_perfBuf.idx] = deltaMs;
  _perfBuf.idx = (_perfBuf.idx + 1) % _perfBuf.workMs.length;
  if (_perfBuf.count < _perfBuf.workMs.length) _perfBuf.count++;
  requestAnimationFrame(animate);
}

// Read-only 3D scene diagnostics for automated Modeler Journey & Visual Physics Audits
window.__PITCRAFT_AUDIT__ = {
  focusAlert(idx = 0) {
    const al = (S.lastAlerts || [])[idx];
    return focusFeedbackAlert(al);
  },
  perf() {
    const n = _perfBuf.count || 1;
    const uArr = Array.from(_perfBuf.updateMs.subarray(0, n)).sort((a, b) => a - b);
    const wArr = Array.from(_perfBuf.workMs.subarray(0, n)).sort((a, b) => a - b);
    const dArr = Array.from(_perfBuf.deltaMs.subarray(0, n)).sort((a, b) => a - b);
    const p50 = (arr) => Number((arr[Math.floor(arr.length * 0.5)] || 0).toFixed(2));
    const p95 = (arr) => Number((arr[Math.min(arr.length - 1, Math.floor(arr.length * 0.95))] || 0).toFixed(2));
    const d50 = p50(dArr);
    return {
      samples: n,
      jsUpdateMsP50: p50(uArr),
      jsUpdateMsP95: p95(uArr),
      jsWorkMsP50: p50(wArr),
      jsWorkMsP95: p95(wArr),
      jsWorkMsMax: Number((wArr[wArr.length - 1] || 0).toFixed(2)),
      frameDeltaMsP50: d50,
      frameDeltaMsP95: p95(dArr),
      estFps: d50 > 0 ? Number((1000 / d50).toFixed(1)) : 0,
      drawCalls: renderer.info.render.calls,
      triangles: renderer.info.render.triangles,
      layoutRebuilds: S.layoutRebuildCount || 0,
      geometries: renderer.info.memory.geometries,
      textures: renderer.info.memory.textures,
      constructionRigs: S.constructionRigs.length,
      tsfPonds: S.tsfPonds.length,
      camGliding: Boolean(_camGlide),
    };
  },
  setCamera(tx, ty, tz, cx, cy, cz) {
    const gz = (x, y) => (S.heights ? heightAt(x, y) : S.zRef);
    const targetZ = Number.isFinite(tz) ? tz : gz(tx, ty);
    const camZ = Number.isFinite(cz) ? cz : targetZ + 60;
    controls.target.copy(toV(tx, ty, targetZ));
    camera.position.copy(toV(cx, cy, camZ));
    controls.update();
    return {
      target: [tx, ty, Number(targetZ.toFixed(2))],
      camera: [cx, cy, Number(camZ.toFixed(2))],
    };
  },
  snapshot() {
    const gz = (x, y) => (S.heights ? heightAt(x, y) : S.zRef);
    const excavators = [];
    for (const [id, ex] of S.excavators.entries()) {
      const p = ex.obj.position;
      const wx = p.x, wy = -p.z, wz = p.y + S.zRef;
      const groundZ = gz(wx, wy);
      excavators.push({
        id,
        state: ex.target?.state || 'unknown',
        wx: Number(wx.toFixed(2)),
        wy: Number(wy.toFixed(2)),
        wz: Number(wz.toFixed(2)),
        groundZ: Number(groundZ.toFixed(2)),
        clearanceM: Number((wz - groundZ).toFixed(2)),
      });
    }
    const trucks = [];
    for (const [id, tr] of S.trucks.entries()) {
      const p = tr.obj.position;
      const wx = p.x, wy = -p.z, wz = p.y + S.zRef;
      const groundZ = gz(wx, wy);
      trucks.push({
        id,
        state: tr.target?.state || 'unknown',
        in_pit: Boolean(tr.target?.in_pit),
        wx: Number(wx.toFixed(2)),
        wy: Number(wy.toFixed(2)),
        wz: Number(wz.toFixed(2)),
        groundZ: Number(groundZ.toFixed(2)),
        clearanceM: Number((wz - groundZ).toFixed(2)),
      });
    }
    const dumpRamps = (S.dumpRamps || []).map((r) => {
      const crestGroundZ = gz(r.crestX, r.crestY);
      return {
        id: r.id,
        crestX: Number(r.crestX.toFixed(2)),
        crestY: Number(r.crestY.toFixed(2)),
        topZ: Number(r.topZ.toFixed(2)),
        crestGroundZ: Number(crestGroundZ.toFixed(2)),
        overhangM: Number((r.topZ - crestGroundZ).toFixed(2)),
      };
    });
    const pits = (S.lastLayout?.pits || []).map((p) => ({
      id: p.id,
      rect: p.rect,
      loading_point: p.loading_point,
      topsoil_stripped: Boolean(p.topsoil_stripped),
      wall_ramp_drop_m: Number(p.wall_ramp?.drop_m ?? 0),
    }));
    const topsoilCrew = [];
    for (const [id, d] of S.topsoilDozers.entries()) {
      const p = d.obj.position;
      const wx = p.x, wy = -p.z, wz = p.y + S.zRef;
      const groundZ = gz(wx, wy);
      topsoilCrew.push({ kind: 'dozer', id, wx: Number(wx.toFixed(2)), wy: Number(wy.toFixed(2)), wz: Number(wz.toFixed(2)), groundZ: Number(groundZ.toFixed(2)), clearanceM: Number((wz - groundZ).toFixed(2)) });
    }
    if (S.topsoilLoader) {
      const p = S.topsoilLoader.obj.position;
      const wx = p.x, wy = -p.z, wz = p.y + S.zRef;
      const groundZ = gz(wx, wy);
      topsoilCrew.push({ kind: 'loader', id: 1, wx: Number(wx.toFixed(2)), wy: Number(wy.toFixed(2)), wz: Number(wz.toFixed(2)), groundZ: Number(groundZ.toFixed(2)), clearanceM: Number((wz - groundZ).toFixed(2)) });
    }
    for (const [id, tr] of S.topsoilTrucks.entries()) {
      const p = tr.obj.position;
      const wx = p.x, wy = -p.z, wz = p.y + S.zRef;
      const groundZ = gz(wx, wy);
      topsoilCrew.push({ kind: 'truck', id, state: tr.target?.state || 'unknown', wx: Number(wx.toFixed(2)), wy: Number(wy.toFixed(2)), wz: Number(wz.toFixed(2)), groundZ: Number(groundZ.toFixed(2)), clearanceM: Number((wz - groundZ).toFixed(2)) });
    }
    const s = S.lastStats || {};
    return {
      tool: S.tool,
      running: S.running,
      simTime: S.simTime,
      zRef: S.zRef,
      blastActive: S.blastEffects.length,
      blastWaveHoles: S.blastEffects.reduce((n, fx) => n + (fx.waveHoles?.length || 0), 0),
      pits,
      excavators,
      trucks,
      topsoilCrew,
      dumpRamps,
      readiness: S.lastReadiness || {},
      stats: {
        tonnes_dug: Number(s.tonnes_dug ?? 0),
        explosives_kg: Number(s.explosives_kg ?? 0),
        pit_progress: Number(s.pit_progress ?? 0),
        pit_bench: Number(s.pit_bench ?? 0),
        mass_balance_error_t: Number(s.mass_balance_error_t ?? 0),
        water_balance_error_m3: Number(s.water_balance_error_m3 ?? 0),
      },
    };
  },
};

log('Welcome to PitCraft. Pick a deposit preset, click Subsurface 3D to inspect the orebody in place, draw tools on the left, or ask the AI.');
await loadFull();
lastPoll = performance.now();
poll();
animate();

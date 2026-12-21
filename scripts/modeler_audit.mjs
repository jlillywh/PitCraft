#!/usr/bin/env node
/**
 * PitCraft Modeler Journey & 3D Visual Physics Audit
 *
 * Walks through PitCraft as a real mining engineer / modeler in headless Chrome
 * and catches visual, layout, UX, and 3D-physics issues that backend unit tests miss:
 *   1. Top Menu Bar / Action Bar height & non-wrapping (catches stale CSS/HTML mismatch)
 *   2. Full-height left DRAW toolbar (all 16 physical tools visible, zero action mix-in)
 *   3. Bottom-center Console placement & zero panel overlaps across all panels
 *   4. Interactive Menu Bar dropdown walkthrough (File, View, Explore, Operations, Simulation)
 *   5. Safe Day 1 pre-strip startup gate (Start blocked until Strip Topsoil -> Free-Dig OB, 0 kg explosives)
 *   6. 3D Visual Physics checks via window.__PITCRAFT_AUDIT__:
 *      - Zero buried excavators or trucks (above actual terrain surface on every frame)
 *      - Excavator aligned to East haul-road portal even when West topsoil road was built first
 *      - Zero overlapping trucks tipping at dump crests
 *      - Zero floating "diving board" dump crest overhangs
 *      - Zero trucks inside pit footprint during an active blast plume
 *   7. Deep-pit Day 3 wall-ramp & HUD clock refresh check + closed mass/water balances
 *   8. Component Inspector position check (never encroaches into top menu bar)
 *
 * Usage:
 *   node scripts/modeler_audit.mjs [--url http://127.0.0.1:8001] [--screenshots ./audit_shots]
 */

import { spawn } from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import path from 'node:path';
import process from 'node:process';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');
const VIEW_W = 1440;
const VIEW_H = 900;

function parseArgs(argv) {
  const out = { url: null, screenshots: null };
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === '--url' && argv[i + 1]) out.url = argv[++i];
    else if ((argv[i] === '--screenshots' || argv[i] === '--screenshot-dir') && argv[i + 1]) out.screenshots = argv[++i];
  }
  return out;
}

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function assert(cond, msg) {
  if (!cond) throw new Error(`AUDIT FAILED: ${msg}`);
}

function findChrome() {
  const envBin = process.env.CHROME_BIN || process.env.CHROMIUM_BIN;
  if (envBin && fs.existsSync(envBin)) return envBin;
  const home = process.env.HOME || '';
  const pwDir = path.join(home, '.cache', 'ms-playwright');
  if (fs.existsSync(pwDir)) {
    const dirs = fs.readdirSync(pwDir).filter((d) => d.startsWith('chromium-')).sort().reverse();
    for (const d of dirs) {
      for (const rel of ['chrome-linux64/chrome', 'chrome-linux/chrome']) {
        const p = path.join(pwDir, d, rel);
        if (fs.existsSync(p)) return p;
      }
    }
  }
  for (const p of ['/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser']) {
    if (fs.existsSync(p)) return p;
  }
  throw new Error('Could not find Chrome/Chromium binary (set CHROME_BIN).');
}

function getFreePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.unref();
    srv.on('error', reject);
    srv.listen(0, '127.0.0.1', () => {
      const { port } = srv.address();
      srv.close(() => resolve(port));
    });
  });
}

async function waitForHttp(url, timeoutMs = 20000) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeoutMs) {
    try {
      const r = await fetch(url);
      if (r.ok) return;
    } catch {}
    await sleep(150);
  }
  throw new Error(`Timed out waiting for ${url}`);
}

function startDjangoServer(port) {
  const py = fs.existsSync(path.join(ROOT, '.venv/bin/python'))
    ? path.join(ROOT, '.venv/bin/python')
    : 'python3';
  const child = spawn(py, ['manage.py', 'runserver', `127.0.0.1:${port}`, '--noreload'], {
    cwd: ROOT,
    stdio: ['ignore', 'pipe', 'pipe'],
    env: { ...process.env, PYTHONUNBUFFERED: '1' },
  });
  let stderr = '';
  child.stderr.on('data', (c) => { stderr += c.toString(); });
  child.on('exit', (code) => {
    if (code && code !== 0 && !child.killed) {
      console.error(`Django exited (${code}):\n${stderr}`);
    }
  });
  return child;
}

async function launchChrome(bin) {
  const port = await getFreePort();
  const child = spawn(bin, [
    '--headless=new',
    '--no-sandbox',
    '--disable-gpu-sandbox',
    '--use-gl=angle',
    '--use-angle=swiftshader',
    '--enable-unsafe-swiftshader',
    '--ignore-gpu-blocklist',
    `--remote-debugging-port=${port}`,
    `--window-size=${VIEW_W},${VIEW_H}`,
    'about:blank',
  ], { stdio: ['ignore', 'ignore', 'pipe'] });
  await waitForHttp(`http://127.0.0.1:${port}/json/list`, 15000);
  const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  const page = targets.find((t) => t.type === 'page') || targets[0];
  if (!page?.webSocketDebuggerUrl) throw new Error('No Chrome CDP page target found');
  return { child, wsUrl: page.webSocketDebuggerUrl };
}

class CDP {
  constructor(wsUrl) {
    this.wsUrl = wsUrl;
    this.id = 0;
    this.pending = new Map();
    this.listeners = new Map();
  }
  async connect() {
    this.ws = new WebSocket(this.wsUrl);
    await new Promise((res, rej) => {
      this.ws.addEventListener('open', res, { once: true });
      this.ws.addEventListener('error', rej, { once: true });
    });
    this.ws.addEventListener('message', (ev) => {
      const m = JSON.parse(ev.data);
      if (m.id && this.pending.has(m.id)) {
        const { resolve, reject } = this.pending.get(m.id);
        this.pending.delete(m.id);
        if (m.error) reject(new Error(m.error.message || JSON.stringify(m.error)));
        else resolve(m.result);
      } else if (m.method) {
        for (const fn of this.listeners.get(m.method) || []) fn(m.params);
      }
    });
  }
  on(method, fn) {
    if (!this.listeners.has(method)) this.listeners.set(method, []);
    this.listeners.get(method).push(fn);
  }
  send(method, params = {}) {
    return new Promise((resolve, reject) => {
      const id = ++this.id;
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  async evalJS(expression) {
    const r = await this.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) {
      throw new Error(`Page JS error: ${r.exceptionDetails.exception?.description || r.exceptionDetails.text}`);
    }
    return r.result ? r.result.value : undefined;
  }
  close() {
    try { this.ws?.close(); } catch {}
  }
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  if (args.screenshots) fs.mkdirSync(args.screenshots, { recursive: true });

  const chromeBin = findChrome();
  let server = null;
  let baseUrl = args.url;
  const ownServer = !baseUrl;
  if (ownServer) {
    const port = await getFreePort();
    server = startDjangoServer(port);
    baseUrl = `http://127.0.0.1:${port}`;
    await waitForHttp(`${baseUrl}/api/state`, 20000);
  }

  const chrome = await launchChrome(chromeBin);
  const cdp = new CDP(chrome.wsUrl);
  const errors = [];

  try {
    await cdp.connect();
    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');
    await cdp.send('Network.enable');
    await cdp.send('Emulation.setDeviceMetricsOverride', {
      width: VIEW_W, height: VIEW_H, deviceScaleFactor: 1, mobile: false,
    });

    cdp.on('Runtime.exceptionThrown', (p) => {
      errors.push(`JS Exception: ${p.exceptionDetails?.exception?.description || p.exceptionDetails?.text}`);
    });
    cdp.on('Runtime.consoleAPICalled', (p) => {
      if (p.type === 'error') {
        errors.push(`Console error: ${(p.args || []).map((a) => a.value ?? a.description ?? '').join(' ')}`);
      }
    });
    cdp.on('Network.responseReceived', (p) => {
      if (p.response.status >= 400 && !p.response.url.endsWith('/favicon.ico')) {
        errors.push(`HTTP ${p.response.status}: ${p.response.url}`);
      }
    });

    const waitFor = async (expr, desc, timeoutMs = 15000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < timeoutMs) {
        if (await cdp.evalJS(expr)) return;
        await sleep(120);
      }
      throw new Error(`Timed out waiting for: ${desc}`);
    };

    const clickEl = async (selector) => {
      const info = await cdp.evalJS(`(() => {
        const el = document.querySelector(${JSON.stringify(selector)});
        if (!el) return null;
        const r = el.getBoundingClientRect();
        if (r.width <= 0 || r.height <= 0) return { hidden: true };
        const cx = Math.round(r.left + r.width / 2);
        const cy = Math.round(r.top + r.height / 2);
        const hit = document.elementFromPoint(cx, cy);
        return {
          x: cx, y: cy, disabled: Boolean(el.disabled),
          covered: Boolean(hit && hit !== el && !el.contains(hit)),
          hitId: hit ? (hit.id || hit.className || hit.tagName) : 'none',
        };
      })()`);
      assert(info && !info.hidden, `Element not visible: ${selector}`);
      assert(!info.disabled, `Element disabled: ${selector}`);
      assert(!info.covered, `Element ${selector} covered by ${info.hitId}`);
      await cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: info.x, y: info.y });
      await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: info.x, y: info.y, button: 'left', clickCount: 1 });
      await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: info.x, y: info.y, button: 'left', clickCount: 1 });
      await sleep(160);
    };

    const pressKey = async (key) => {
      await cdp.send('Input.dispatchKeyEvent', { type: 'keyDown', key });
      await cdp.send('Input.dispatchKeyEvent', { type: 'keyUp', key });
      await sleep(120);
    };

    const snap = async (filename) => {
      if (!args.screenshots) return;
      const shot = await cdp.send('Page.captureScreenshot', { format: 'png' });
      fs.writeFileSync(path.join(args.screenshots, filename), Buffer.from(shot.data, 'base64'));
    };

    const audit3D = async (label) => {
      const s = await cdp.evalJS(`window.__PITCRAFT_AUDIT__?.snapshot()`);
      assert(s && typeof s === 'object', `[${label}] window.__PITCRAFT_AUDIT__ missing`);

      // 1. No buried excavators or trucks
      for (const ex of s.excavators) {
        assert(ex.clearanceM >= -0.25, `[${label}] Excavator EX${ex.id} buried underground! wz=${ex.wz}, groundZ=${ex.groundZ}`);
      }
      for (const tr of s.trucks) {
        assert(tr.clearanceM >= -0.25, `[${label}] Truck T${tr.id} (${tr.state}) buried underground! wz=${tr.wz}, groundZ=${tr.groundZ}`);
      }
      for (const eq of (s.topsoilCrew || [])) {
        assert(eq.clearanceM >= -0.25, `[${label}] Topsoil ${eq.kind} #${eq.id} buried underground! wz=${eq.wz}, groundZ=${eq.groundZ}`);
      }

      // 2. No overlapping trucks concurrently dumping on top of each other
      const dumpers = s.trucks.filter((t) => t.state === 'dump');
      for (let i = 0; i < dumpers.length; i++) {
        for (let j = i + 1; j < dumpers.length; j++) {
          const d = Math.hypot(dumpers[i].wx - dumpers[j].wx, dumpers[i].wy - dumpers[j].wy);
          assert(d >= 4.0, `[${label}] Overlapping dumping trucks T${dumpers[i].id} & T${dumpers[j].id} (dist=${d.toFixed(1)} m)`);
        }
      }

      // 3. No trucks visually inside pit footprint while blast plume is active
      if (s.blastActive > 0 && s.pits.length) {
        const [px, py, pw, pl] = s.pits[0].rect;
        for (const tr of s.trucks) {
          const inside = tr.wx > px + 2 && tr.wx < px + pw - 2 && tr.wy > py + 2 && tr.wy < py + pl - 2;
          assert(!inside, `[${label}] Truck T${tr.id} inside pit during active blast plume at (${tr.wx}, ${tr.wy})!`);
        }
      }

      // 4. No floating "diving board" dump crest overhang
      for (const r of s.dumpRamps) {
        assert(r.overhangM <= 1.8, `[${label}] Floating diving-board apron on Dump ${r.id}: overhang=${r.overhangM} m`);
      }

      // 5. Exact mass & water balance closure
      assert(Math.abs(s.stats.mass_balance_error_t) < 1e-4, `[${label}] Mass balance error: ${s.stats.mass_balance_error_t}`);
      assert(Math.abs(s.stats.water_balance_error_m3) < 1e-3, `[${label}] Water balance error: ${s.stats.water_balance_error_m3}`);
      return s;
    };

    const apiPost = async (ep, payload) => {
      return cdp.evalJS(`(async () => {
        const csrf = (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || '';
        const r = await fetch(${JSON.stringify(ep)}, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf },
          body: ${JSON.stringify(JSON.stringify(payload))},
        });
        return r.json();
      })()`);
    };

    // --------------------------------------------------------- STAGE 1: Load & Layout Geometry Audit
    console.log('[Audit 1] Load PitCraft and audit Menu Bar, full-height DRAW toolbar, Console bay & overlaps');
    await cdp.send('Page.navigate', { url: `${baseUrl}/` });
    await waitFor(
      `document.querySelector('#view canvas') && typeof window.__PITCRAFT_AUDIT__?.snapshot === 'function'`,
      'Three.js canvas and audit hook ready',
      20000
    );
    await sleep(400);

    const geom = await cdp.evalJS(`(() => {
      const rect = (sel) => {
        const el = document.querySelector(sel);
        if (!el) return null;
        const r = el.getBoundingClientRect();
        return { top: r.top, bottom: r.bottom, left: r.left, right: r.right, width: r.width, height: r.height,
                 scrollH: el.scrollHeight, clientH: el.clientHeight };
      };
      const tbTools = [...document.querySelectorAll('#toolbar .tool-btn')].map((b) => b.dataset.tool);
      return {
        topbar: rect('#topbar'),
        menubar: rect('.menubar'),
        actionbar: rect('.actionbar'),
        toolbar: rect('#toolbar'),
        stats: rect('#stats'),
        console: rect('#console'),
        tbTools,
      };
    })()`);

    assert(geom.menubar && geom.menubar.height <= 38, `Menubar too tall/wrapped: ${geom.menubar?.height}px`);
    assert(geom.actionbar && geom.actionbar.height <= 46, `Actionbar too tall/wrapped: ${geom.actionbar?.height}px`);
    assert(geom.topbar && geom.topbar.height <= 90, `Topbar bloated (stale HTML/CSS mismatch?): ${geom.topbar?.height}px`);
    assert(geom.toolbar.top >= geom.topbar.bottom - 1, `DRAW toolbar overlapped topbar`);
    assert(geom.toolbar.bottom >= VIEW_H - 18, `DRAW toolbar not full height (bottom=${geom.toolbar.bottom} vs ${VIEW_H})`);
    assert(geom.toolbar.scrollH <= geom.toolbar.clientH + 6, `DRAW toolbar clipped/scrollable at ${VIEW_H}px (${geom.toolbar.scrollH} > ${geom.toolbar.clientH})`);
    assert(geom.console.left >= geom.toolbar.right - 1, `Console overlapped DRAW toolbar (${geom.console.left} < ${geom.toolbar.right})`);
    assert(geom.console.right <= geom.stats.left + 1, `Console overlapped Dashboard (${geom.console.right} > ${geom.stats.left})`);
    assert(geom.stats.top >= geom.topbar.bottom - 1, `Dashboard overlapped topbar`);
    for (const forbidden of ['drill', 'drill_grid', 'blast_strip', 'assign']) {
      assert(!geom.tbTools.includes(forbidden), `Action tool "${forbidden}" leaked into physical DRAW toolbar!`);
    }
    assert(geom.tbTools.length === 16, `Expected 16 physical DRAW tools (Orbit + 15 structures), got ${geom.tbTools.length}`);

    // --------------------------------------------------------- STAGE 2: Top Menu Bar Walkthrough
    console.log('[Audit 2] Walk through all 5 top Menu Bar dropdowns & Explore -> Drill Grid');
    for (const [btnSel, menuSel] of [
      ['#menu-file-btn', '#menu-file'],
      ['#menu-view-btn', '#menu-view'],
      ['#menu-explore-btn', '#menu-explore'],
      ['#menu-ops-btn', '#menu-ops'],
      ['#menu-sim-btn', '#menu-sim'],
    ]) {
      await clickEl(btnSel);
      const mr = await cdp.evalJS(`(() => {
        const el = document.querySelector(${JSON.stringify(menuSel)});
        if (!el || el.hidden) return null;
        const r = el.getBoundingClientRect();
        return { left: r.left, right: r.right, top: r.top, bottom: r.bottom, width: r.width, height: r.height };
      })()`);
      assert(mr && mr.width > 120 && mr.height > 40, `Menu ${menuSel} did not open cleanly`);
      assert(mr.right <= VIEW_W && mr.bottom <= VIEW_H, `Menu ${menuSel} clipped outside viewport`);
    }
    await snap('01-menu-open.png');
    await pressKey('Escape');
    const anyMenuOpen = await cdp.evalJS(`Boolean(document.querySelector('.menu-item.open'))`);
    assert(!anyMenuOpen, 'Escape did not close open menu dropdown');

    // Open Explore -> Drill Grid, check mode badge & tool-options non-overlap, Escape back to Orbit
    await clickEl('#menu-explore-btn');
    await clickEl('.tool-btn[data-tool="drill_grid"]');
    const modeTxt = await cdp.evalJS(`document.getElementById('active-mode-name')?.textContent`);
    assert(modeTxt === 'Drill Grid', `Expected Mode badge "Drill Grid", got "${modeTxt}"`);
    const optOverlap = await cdp.evalJS(`(() => {
      const b = document.getElementById('topbar').getBoundingClientRect();
      const o = document.getElementById('tool-options').getBoundingClientRect();
      const t = document.getElementById('toolbar').getBoundingClientRect();
      return o.top < b.bottom - 1 || o.left < t.right - 1;
    })()`);
    assert(!optOverlap, '#tool-options overlapped #topbar or #toolbar');
    await pressKey('Escape');
    const modeBack = await cdp.evalJS(`document.getElementById('active-mode-name')?.textContent`);
    assert(modeBack === 'Orbit', `Expected Escape to return to Orbit, got "${modeBack}"`);

    // --------------------------------------------------------- STAGE 3: Day 1 Starter Mine & Safe Pre-Strip Gate
    console.log('[Audit 3] Build pristine Day 1 mine (West topsoil road first, East haul road second) & audit safe startup');
    if (ownServer) {
      await apiPost('/api/command', { text: 'reset' });
      const build = async (name, a) => {
        const r1 = await apiPost('/api/tool', { name, args: a });
        assert(r1.ok, `Tool ${name} failed: ${JSON.stringify(r1)}`);
        const r2 = await apiPost('/api/tool', { name: 'confirm_build', args: {} });
        assert(r2.ok, `confirm_build after ${name} failed: ${JSON.stringify(r2)}`);
      };
      await apiPost('/api/tool', { name: 'drill_grid', args: { x: 155, y: 150, width: 80, length: 80, spacing_m: 40, depth_m: 50 } });
      await build('propose_pit', { x: 155, y: 150, width: 90, length: 80, depth: 25, batter_angle_deg: 70, berm_width_m: 4 });
      await build('propose_topsoil_stockpile', { x: 50, y: 155, width: 70, length: 60, lift_height: 5 });
      await build('propose_dump', { x: 330, y: 260, width: 100, length: 90, lift_height: 10 });
      await build('propose_stockpile', { x: 330, y: 140, width: 80, length: 80, lift_height: 10 });
      await build('propose_paf_dump', { x: 330, y: 30, width: 80, length: 75, lift_height: 10 });
      await build('propose_plant', { x: 200, y: 290, width: 70, length: 45, route: 'cil', throughput_tpd: 4000, recovery: 0.92 });
      await build('propose_tsf', { x: 45, y: 265, width: 115, length: 95, dam_height_m: 15 });
      // WEST topsoil road FIRST (regression trap!), EAST haul roads SECOND
      await build('propose_haul_road', { points: [[150, 185], [125, 185]] });
      await build('propose_haul_road', { points: [[250, 190], [295, 190], [295, 305], [325, 305]] });
      await build('propose_haul_road', { points: [[295, 190], [325, 180]] });
      await build('propose_haul_road', { points: [[295, 190], [295, 70], [325, 70]] });
      await build('propose_conveyor', { stockpile_id: 3, plant_id: 1, points: [[330, 210], [270, 305]] });
      await build('propose_pipeline', { plant_id: 1, tsf_id: 1, points: [[200, 312], [160, 312]] });
      await build('propose_water_pond', { x: 215, y: 40, width: 50, length: 45, kind: 'contact_pond', depth_m: 4.0 });
      await apiPost('/api/tool', { name: 'assign_excavator', args: { pit_id: 1, dump_id: 2, stockpile_id: 3, paf_dump_id: 4 } });
      await apiPost('/api/tool', { name: 'buy_equipment', args: { kind: 'excavator', count: 1 } });
      await apiPost('/api/tool', { name: 'buy_equipment', args: { kind: 'truck', count: 3 } });
      await apiPost('/api/command', { text: 'autoblast on' });
      await apiPost('/api/command', { text: 'speed 1' });
      // Reload browser view cleanly to pick up full state
      await cdp.send('Page.navigate', { url: `${baseUrl}/` });
      await waitFor(`window.__PITCRAFT_AUDIT__?.snapshot()?.excavators?.length >= 2`, '2 excavators rendered', 35000);
      await sleep(500);
    }

    const day1Snap = await audit3D('day1-idle');
    assert(day1Snap.pits.length === 1, 'Expected Pit 1');
    const lp = day1Snap.pits[0].loading_point;
    assert(lp && lp[0] >= 245, `Pit loading point misaligned (expected East x>=245, got ${JSON.stringify(lp)})`);
    const ex1 = day1Snap.excavators.find((e) => e.id === 1);
    assert(ex1, 'EX1 missing from 3D scene');
    const dExLp = Math.hypot(ex1.wx - lp[0], ex1.wy - lp[1]);
    assert(dExLp <= 25, `EX1 (${ex1.wx},${ex1.wy}) far from East haul road entrance (${lp[0]},${lp[1]}), dist=${dExLp.toFixed(1)} m`);

    const skipSpec = async (spec) => {
      await cdp.evalJS(`(() => {
        const sel = document.getElementById('sel-skip');
        sel.value = ${JSON.stringify(spec)};
        sel.dispatchEvent(new Event('change', { bubbles: true }));
      })()`);
      await waitFor(`!document.getElementById('sel-skip').disabled && document.getElementById('sel-skip').value === ''`, `Skip ${spec}`, 25000);
    };

    // Test Safe Pre-Strip Startup Gate + Progressive Topsoil Stripping Crew (2 Dozers + 1 Loader + 2 Trucks)
    if (!day1Snap.pits[0].topsoil_stripped) {
      // Attempt 1: Click Start with topsoil intact -> MUST block & keep 0 explosions!
      await clickEl('#btn-play');
      await sleep(300);
      const sGate1 = await audit3D('gate-before-topsoil');
      assert(!sGate1.running, 'Start should be blocked while pit topsoil is intact!');
      assert(sGate1.stats.explosives_kg === 0 && sGate1.blastActive === 0, 'Premature explosion occurred with topsoil intact!');

      // Step 1: Strip Topsoil -> launches simulated dozers, wheel loader & topsoil trucks at 1x speed!
      await clickEl('#btn-strip-topsoil');
      await waitFor(`(window.__PITCRAFT_AUDIT__?.snapshot()?.topsoilCrew?.length || 0) >= 5`, 'Topsoil stripping crew (2 dozers + 1 loader + 2 trucks) spawned', 10000);
      await apiPost('/api/command', { text: 'advance 15 min' });
      await sleep(1600);
      const tsLive = await audit3D('topsoil-crew-live');
      assert(tsLive.running, 'Expected simulation running at 1x during progressive topsoil stripping');
      assert(!tsLive.readiness.topsoil_stripped, 'Topsoil should strip progressively, not teleport instantaneously!');
      assert(tsLive.stats.explosives_kg === 0, 'Zero explosives allowed during topsoil stripping');
      await snap('02a-topsoil-crew-live.png');

      // Pause & fast-forward +6 h so topsoil crew finishes cleanly
      await clickEl('#btn-play');
      await skipSpec('6 h');
      await waitFor(`window.__PITCRAFT_AUDIT__?.snapshot()?.readiness?.topsoil_stripped === true`, 'Topsoil stripping completed after skip');

      // Attempt 2: Click Start before Free-Dig OB -> MUST block & keep 0 explosions!
      await clickEl('#btn-play');
      await sleep(300);
      const sGate2 = await audit3D('gate-before-ob');
      assert(!sGate2.running, 'Start should be blocked before Bench 1 Free-Dig OB is released!');
      assert(sGate2.stats.explosives_kg === 0 && sGate2.blastActive === 0, 'Premature explosion occurred before Free-Dig OB!');

      // Step 2: Free-Dig OB
      await clickEl('#btn-strip-ob');
      await waitFor(`window.__PITCRAFT_AUDIT__?.snapshot()?.readiness?.overburden_ready === true`, 'Overburden released');
    }

    // Step 3: Start Hauling -> verify Start button flips immediately to Pause, runs cleanly with 0 kg explosives!
    await apiPost('/api/command', { text: 'speed 20' });
    await clickEl('#btn-play');
    await waitFor(`window.__PITCRAFT_AUDIT__?.snapshot()?.running === true`, 'Simulation started');
    const playTxtRunning = await cdp.evalJS(`document.getElementById('btn-play')?.textContent || ''`);
    assert(playTxtRunning.includes('Pause'), `Expected Start button to change to Pause when running, got "${playTxtRunning}"`);
    for (let k = 0; k < 5; k++) {
      await sleep(550);
      const liveS = await audit3D(`bench1-live-${k}`);
      assert(liveS.stats.explosives_kg === 0, `Unexpected explosives on Bench 1 free-dig: ${liveS.stats.explosives_kg} kg`);
    }
    await snap('02-bench1-hauling.png');
    await clickEl('#btn-play'); // Pause before skipping
    await waitFor(`window.__PITCRAFT_AUDIT__?.snapshot()?.running === false`, 'Simulation paused');
    const playTxtPaused = await cdp.evalJS(`document.getElementById('btn-play')?.textContent || ''`);
    assert(playTxtPaused.includes('Start'), `Expected Pause button to change back to Start when paused, got "${playTxtPaused}"`);

    // --------------------------------------------------------- STAGE 4: Skip to Day 3 Deep Pit & Audit 3D Ramps
    console.log('[Audit 4] Skip +2 days to deep pit & audit wall ramps, dump crests, HUD clock & balances');
    await skipSpec('1 d');
    await waitFor(`document.getElementById('clock').textContent.includes('Day 2')`, 'HUD clock updated to Day 2');
    await skipSpec('1 d');
    await waitFor(`document.getElementById('clock').textContent.includes('Day 3')`, 'HUD clock updated to Day 3');

    await clickEl('#btn-play');
    for (let k = 0; k < 4; k++) {
      await sleep(550);
      await audit3D(`day3-live-${k}`);
    }
    const day3Snap = await audit3D('day3-final');
    assert(day3Snap.stats.tonnes_dug > 15000, `Expected >15,000 t dug by Day 3, got ${day3Snap.stats.tonnes_dug}`);
    assert(day3Snap.pits[0].wall_ramp_drop_m > 0.35, `Expected active in-pit wall ramp by Day 3 (drop=${day3Snap.pits[0].wall_ramp_drop_m} m)`);
    await snap('03-day3-deep-pit.png');
    await clickEl('#btn-play'); // Pause

    // --------------------------------------------------------- STAGE 5: Component Inspector Bounds Audit
    console.log('[Audit 5] Verify component inspector opens cleanly below topbar & right of DRAW toolbar');
    await apiPost('/api/tool', { name: 'control_camera', args: { target: 'pit:1', inspect: true } });
    await waitFor(`!document.getElementById('map-inspector').hidden`, 'Map inspector pinned');
    const inspCheck = await cdp.evalJS(`(() => {
      const b = document.getElementById('topbar').getBoundingClientRect();
      const t = document.getElementById('toolbar').getBoundingClientRect();
      const i = document.getElementById('map-inspector').getBoundingClientRect();
      return {
        topOk: i.top >= b.bottom - 1,
        leftOk: i.left >= t.right - 1,
        title: document.getElementById('insp-title')?.textContent || '',
        rows: document.querySelectorAll('#insp-rows dt').length,
      };
    })()`);
    assert(inspCheck.topOk, 'Map inspector encroached into topbar!');
    assert(inspCheck.leftOk, 'Map inspector overlapped DRAW toolbar!');
    assert(inspCheck.rows >= 3, `Map inspector missing telemetry rows (got ${inspCheck.rows})`);
    await snap('04-inspector.png');

    // --------------------------------------------------------- STAGE 6: Restart Sim (Keep Mine, Rewind to Day 1)
    console.log('[Audit 6] Click Restart Sim and verify Day 1 rewind keeps all infrastructure unexcavated');
    await clickEl('#btn-restart-sim');
    await waitFor(
      `document.getElementById('clock').textContent.includes('Day 1 00:00:00') && window.__PITCRAFT_AUDIT__?.snapshot()?.stats?.tonnes_dug === 0`,
      'Restart Sim rewound cleanly to Day 1 00:00:00',
      15000
    );
    await sleep(400);
    const rewound = await audit3D('after-restart-sim');
    assert(rewound.pits.length === 1 && !rewound.pits[0].topsoil_stripped, 'Expected Pit 1 preserved with topsoil intact after Restart Sim');
    assert(rewound.excavators.length >= 2 && rewound.trucks.length >= 6, 'Expected fleet preserved after Restart Sim');
    assert(!rewound.running, 'Expected simulation paused after Restart Sim');
    const playAfterRestart = await cdp.evalJS(`document.getElementById('btn-play')?.textContent || ''`);
    assert(playAfterRestart.includes('Start'), `Expected Start button after Restart Sim, got "${playAfterRestart}"`);

    assert(errors.length === 0, `Browser errors detected:\n${errors.join('\n')}`);
    console.log('\n✅ MODELER JOURNEY & 3D VISUAL PHYSICS AUDIT PASSED ALL 6 STAGES!');
    console.log(`   Day 3: dug=${Math.round(day3Snap.stats.tonnes_dug).toLocaleString()} t | ramp_drop=${day3Snap.pits[0].wall_ramp_drop_m} m | EX/Trucks above grade=100% | errors=0`);
  } finally {
    cdp.close();
    try { chrome.child.kill('SIGTERM'); } catch {}
    if (server) {
      try { server.kill('SIGTERM'); } catch {}
    }
  }
}

main().catch((err) => {
  console.error('\n❌ MODELER AUDIT FAILED:\n', err.stack || err.message);
  process.exit(1);
});

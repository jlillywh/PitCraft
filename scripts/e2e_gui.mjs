#!/usr/bin/env node
/**
 * PitCraft End-to-End GUI Test Runner (Zero external npm dependencies).
 *
 * Launches a live Django server + headless Chrome via native Chrome DevTools
 * Protocol (CDP) and walks through the complete open-pit mining lifecycle
 * purely through real GUI clicks, 3D canvas drags, and HUD assertions:
 *
 *   1. Boot, layout non-overlap check, and panel expand/collapse toggles
 *   2. Exploration Drill Grid (canvas drag) -> Core Log -> Subsurface 3D
 *   3. Build Pit (canvas drag + confirm + auto-return to Orbit + FoS check)
 *   4. Build Topsoil Pile + Haul Road -> Strip Topsoil (Mine Sequence 2 & 3)
 *   5. Build Waste Dump + Haul Road -> Free-Dig OB (Mine Sequence 4)
 *   6. Build Ore Stockpile, PAF Dump, Haul Roads, Processing Plant, TSF
 *   7. Assign Fleet -> verify Plant gating (needs Ore Conveyor -> needs Slurry Pipe -> running)
 *   8. Build Ore Conveyor & Slurry Pipe via GUI -> live playback + Skip +1d ->
 *      Capital Improvements (+Excavator, +Truck, +Bucket Upgrade, +Expand Plant) ->
 *      Skip +1d -> verify closed mass/gold/water balances & zero JS/API errors.
 *
 * Usage:
 *   node scripts/e2e_gui.mjs [--screenshot-dir <dir>] [--url <existing_url>]
 */

import { spawn } from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');

const VIEW_W = 1440;
const VIEW_H = 900;

function parseArgs(argv) {
  const out = { url: null, screenshotDir: null };
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === '--url' && argv[i + 1]) out.url = argv[++i];
    else if (argv[i] === '--screenshot-dir' && argv[i + 1]) out.screenshotDir = argv[++i];
  }
  return out;
}

function findChrome() {
  if (process.env.PITCRAFT_CHROME && fs.existsSync(process.env.PITCRAFT_CHROME)) {
    return process.env.PITCRAFT_CHROME;
  }
  const cacheDir = path.join(os.homedir(), '.cache', 'ms-playwright');
  if (fs.existsSync(cacheDir)) {
    const entries = fs.readdirSync(cacheDir).filter((d) => d.startsWith('chromium-')).sort().reverse();
    for (const dir of entries) {
      for (const rel of ['chrome-linux64/chrome', 'chrome-linux/chrome']) {
        const cand = path.join(cacheDir, dir, rel);
        if (fs.existsSync(cand)) return cand;
      }
    }
  }
  for (const bin of ['/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser']) {
    if (fs.existsSync(bin)) return bin;
  }
  throw new Error('Could not find Chrome/Chromium binary. Set PITCRAFT_CHROME or install Playwright chromium.');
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

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function waitForHttp(url, timeoutMs = 20000) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeoutMs) {
    try {
      const r = await fetch(url);
      if (r.ok) return;
    } catch { /* retry */ }
    await sleep(200);
  }
  throw new Error(`Timed out waiting for ${url}`);
}

function startDjangoServer(port) {
  const py = fs.existsSync(path.join(ROOT, '.venv/bin/python'))
    ? path.join(ROOT, '.venv/bin/python')
    : 'python3';
  const proc = spawn(py, ['manage.py', 'runserver', `127.0.0.1:${port}`, '--noreload'], {
    cwd: ROOT,
    stdio: ['ignore', 'pipe', 'pipe'],
  });
  let stderr = '';
  proc.stderr.on('data', (d) => { stderr += d.toString(); });
  return { proc, getStderr: () => stderr };
}

async function launchChrome(chromeBin) {
  const dbgPort = await getFreePort();
  const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), 'pitcraft-e2e-'));
  const args = [
    '--headless=new',
    '--no-sandbox',
    '--disable-setuid-sandbox',
    '--disable-dev-shm-usage',
    '--enable-webgl',
    '--ignore-gpu-blocklist',
    '--use-gl=angle',
    '--use-angle=swiftshader',
    '--enable-unsafe-swiftshader',
    `--window-size=${VIEW_W},${VIEW_H}`,
    `--remote-debugging-port=${dbgPort}`,
    `--user-data-dir=${userDataDir}`,
    'about:blank',
  ];
  const proc = spawn(chromeBin, args, { stdio: ['ignore', 'pipe', 'pipe'] });
  const listUrl = `http://127.0.0.1:${dbgPort}/json/list`;
  await waitForHttp(listUrl, 15000);
  const targets = await (await fetch(listUrl)).json();
  const pageTarget = targets.find((t) => t.type === 'page') || targets[0];
  if (!pageTarget?.webSocketDebuggerUrl) {
    proc.kill('SIGKILL');
    throw new Error('Chrome did not expose a page DevTools WebSocket target.');
  }
  return { proc, wsUrl: pageTarget.webSocketDebuggerUrl, userDataDir };
}

class CDPClient {
  constructor(wsUrl) {
    this.wsUrl = wsUrl;
    this.nextId = 1;
    this.pending = new Map();
    this.listeners = new Map();
  }

  async connect() {
    this.ws = new WebSocket(this.wsUrl);
    await new Promise((resolve, reject) => {
      this.ws.addEventListener('open', resolve, { once: true });
      this.ws.addEventListener('error', reject, { once: true });
    });
    this.ws.addEventListener('message', (ev) => {
      const msg = JSON.parse(typeof ev.data === 'string' ? ev.data : ev.data.toString());
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(`${msg.error.message} (${msg.error.code})`));
        else resolve(msg.result);
      } else if (msg.method && this.listeners.has(msg.method)) {
        for (const fn of this.listeners.get(msg.method)) fn(msg.params);
      }
    });
  }

  on(method, fn) {
    if (!this.listeners.has(method)) this.listeners.set(method, []);
    this.listeners.get(method).push(fn);
  }

  send(method, params = {}) {
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }

  async evalJS(expression) {
    const res = await this.send('Runtime.evaluate', {
      expression,
      awaitPromise: true,
      returnByValue: true,
    });
    if (res.exceptionDetails) {
      const text = res.exceptionDetails.exception?.description || res.exceptionDetails.text;
      throw new Error(`Page eval error: ${text}`);
    }
    return res.result?.value;
  }

  close() {
    try { this.ws?.close(); } catch { /* ignore */ }
  }
}

/**
 * Exact perspective projection matching PitCraft's initial camera on 500x400 flat terrain:
 *   camera.position = (190, 190, 30), target = (250, 0, -200), fov = 50 deg
 * World (wx, wy, wz=0) -> Three.js (wx, 0, -wy).
 */
function worldToClient(wx, wy, W = VIEW_W, H = VIEW_H) {
  const cx = 190, cy = 190, cz = 30;
  const tx = 250, ty = 0, tz = -200;
  const norm = (v) => {
    const l = Math.hypot(v[0], v[1], v[2]);
    return [v[0] / l, v[1] / l, v[2] / l];
  };
  const cross = (a, b) => [
    a[1] * b[2] - a[2] * b[1],
    a[2] * b[0] - a[0] * b[2],
    a[0] * b[1] - a[1] * b[0],
  ];
  const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];

  const f = norm([tx - cx, ty - cy, tz - cz]); // forward (-Z in camera space)
  const r = norm(cross(f, [0, 1, 0]));         // right (+X)
  const u = cross(r, f);                       // up (+Y)

  const px = wx - cx;
  const py = 0 - cy;
  const pz = -wy - cz;

  const camX = dot([px, py, pz], r);
  const camY = dot([px, py, pz], u);
  const camZ = dot([px, py, pz], f); // positive in front of camera

  const fovRad = (50 * Math.PI) / 180;
  const fScale = 1 / Math.tan(fovRad / 2);
  const aspect = W / H;

  const ndcX = (camX * fScale) / (aspect * camZ);
  const ndcY = (camY * fScale) / camZ;

  return {
    x: Math.round(((ndcX + 1) * 0.5) * W),
    y: Math.round(((1 - ndcY) * 0.5) * H),
  };
}

function assert(cond, msg) {
  if (!cond) throw new Error(`ASSERTION FAILED: ${msg}`);
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  if (args.screenshotDir) fs.mkdirSync(args.screenshotDir, { recursive: true });

  const chromeBin = findChrome();
  let server = null;
  let baseUrl = args.url;
  if (!baseUrl) {
    const port = await getFreePort();
    server = startDjangoServer(port);
    baseUrl = `http://127.0.0.1:${port}`;
    await waitForHttp(`${baseUrl}/api/state`, 20000);
  }

  const chrome = await launchChrome(chromeBin);
  const cdp = new CDPClient(chrome.wsUrl);
  const errors = [];

  try {
    await cdp.connect();
    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');
    await cdp.send('Network.enable');
    await cdp.send('Emulation.setDeviceMetricsOverride', {
      width: VIEW_W,
      height: VIEW_H,
      deviceScaleFactor: 1,
      mobile: false,
    });

    cdp.on('Runtime.exceptionThrown', (p) => {
      const desc = p.exceptionDetails?.exception?.description || p.exceptionDetails?.text || 'Unknown exception';
      errors.push(`JS Exception: ${desc}`);
    });
    cdp.on('Runtime.consoleAPICalled', (p) => {
      if (p.type === 'error') {
        const txt = (p.args || []).map((a) => a.value ?? a.description ?? '').join(' ');
        errors.push(`Console error: ${txt}`);
      }
    });
    cdp.on('Network.responseReceived', (p) => {
      if (p.response.url.includes('/api/') && p.response.status >= 400) {
        errors.push(`API HTTP ${p.response.status}: ${p.response.url}`);
      }
    });

    const waitFor = async (jsCond, desc, timeoutMs = 15000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < timeoutMs) {
        const v = await cdp.evalJS(jsCond);
        if (v) return v;
        await sleep(120);
      }
      throw new Error(`Timed out waiting for: ${desc}`);
    };

    const clickEl = async (selector) => {
      const pt = await cdp.evalJS(`(() => {
        const el = document.querySelector(${JSON.stringify(selector)});
        if (!el) return null;
        el.scrollIntoView({ block: 'nearest' });
        const r = el.getBoundingClientRect();
        if (r.width <= 0 || r.height <= 0) return { hidden: true };
        const cx = Math.round(r.left + r.width / 2);
        const cy = Math.round(r.top + r.height / 2);
        const topEl = document.elementFromPoint(cx, cy);
        return {
          x: cx, y: cy,
          disabled: Boolean(el.disabled),
          hit: topEl ? (topEl.id || topEl.className || topEl.tagName) : 'none',
          covered: Boolean(topEl && topEl !== el && !el.contains(topEl)),
        };
      })()`);
      assert(pt && !pt.hidden, `Element not visible for click: ${selector}`);
      assert(!pt.disabled, `Element is disabled: ${selector}`);
      assert(!pt.covered, `Element ${selector} at (${pt.x},${pt.y}) is covered by "${pt.hit}"`);
      await cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: pt.x, y: pt.y });
      await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: pt.x, y: pt.y, button: 'left', clickCount: 1 });
      await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: pt.x, y: pt.y, button: 'left', clickCount: 1 });
      await sleep(150);
    };

    const clickWorld = async (wx, wy) => {
      const pt = worldToClient(wx, wy);
      const hit = await cdp.evalJS(`(() => {
        const el = document.elementFromPoint(${pt.x}, ${pt.y});
        return el ? { tag: el.tagName, id: el.id || '', cls: String(el.className || '') } : null;
      })()`);
      assert(hit && hit.tag === 'CANVAS',
        `World (${wx},${wy}) projected to (${pt.x},${pt.y}) hit ${JSON.stringify(hit)} instead of CANVAS`);
      await cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: pt.x, y: pt.y });
      await sleep(40);
      await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: pt.x, y: pt.y, button: 'left', clickCount: 1 });
      await sleep(30);
      await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: pt.x, y: pt.y, button: 'left', clickCount: 1 });
      await sleep(120);
    };

    const dragWorldRect = async (wx1, wy1, wx2, wy2) => {
      const p1 = worldToClient(wx1, wy1);
      const p2 = worldToClient(wx2, wy2);
      for (const [lbl, p] of [['start', p1], ['end', p2]]) {
        const hit = await cdp.evalJS(`(() => {
          const el = document.elementFromPoint(${p.x}, ${p.y});
          return el ? { tag: el.tagName, id: el.id || '', cls: String(el.className || '') } : null;
        })()`);
        assert(hit && hit.tag === 'CANVAS',
          `Drag ${lbl} projected to (${p.x},${p.y}) hit ${JSON.stringify(hit)} instead of CANVAS`);
      }
      await cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: p1.x, y: p1.y });
      await sleep(40);
      await cdp.send('Input.dispatchMouseEvent', { type: 'mousePressed', x: p1.x, y: p1.y, button: 'left', clickCount: 1 });
      for (let i = 1; i <= 5; i++) {
        const mx = Math.round(p1.x + ((p2.x - p1.x) * i) / 5);
        const my = Math.round(p1.y + ((p2.y - p1.y) * i) / 5);
        await cdp.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: mx, y: my, buttons: 1 });
        await sleep(25);
      }
      await cdp.send('Input.dispatchMouseEvent', { type: 'mouseReleased', x: p2.x, y: p2.y, button: 'left', clickCount: 1 });
      await sleep(220);
    };

    const confirmPending = async (expectedSubstring) => {
      try {
        await waitFor(`!document.getElementById('pending-bar').hidden`, `pending bar (${expectedSubstring})`, 10000);
      } catch (e) {
        const tail = await cdp.evalJS(`document.getElementById('log').textContent.slice(-400)`);
        throw new Error(`${e.message}\nRecent console log:\n${tail}`);
      }
      const txt = await cdp.evalJS(`document.getElementById('pending-text').textContent`);
      if (expectedSubstring) {
        assert(txt.toLowerCase().includes(expectedSubstring.toLowerCase()),
          `Expected pending bar "${txt}" to include "${expectedSubstring}"`);
      }
      await clickEl('#btn-confirm');
      await waitFor(`document.getElementById('pending-bar').hidden`, `pending bar cleared after confirm`, 10000);
      await sleep(180);
      return txt;
    };

    const checkNoTopbarOverlap = async (stepName) => {
      const overlaps = await cdp.evalJS(`(() => {
        const bar = document.getElementById('topbar').getBoundingClientRect();
        const ids = ['toolbar', 'tool-options', 'stats', 'corelog-panel', 'subsurface-panel', 'save-panel'];
        const bad = [];
        for (const id of ids) {
          const el = document.getElementById(id);
          if (!el || el.hidden) continue;
          const r = el.getBoundingClientRect();
          if (r.height > 0 && r.top < bar.bottom - 1) {
            bad.push({ id, panelTop: Math.round(r.top), barBottom: Math.round(bar.bottom) });
          }
        }
        return bad;
      })()`);
      assert(overlaps.length === 0, `[${stepName}] Panels overlapped topbar: ${JSON.stringify(overlaps)}`);
    };

    const snap = async (filename) => {
      if (!args.screenshotDir) return;
      const { data } = await cdp.send('Page.captureScreenshot', { format: 'png' });
      fs.writeFileSync(path.join(args.screenshotDir, filename), Buffer.from(data, 'base64'));
    };

    const getState = async () => (await fetch(`${baseUrl}/api/state`)).json();

    const step = (n, msg) => console.log(`[Step ${n}] ${msg}`);

    // ------------------------------------------------------------------ 1. Boot & Reset
    step(1, 'Load PitCraft GUI, verify zero overlap, and test panel collapse/expand');
    await cdp.send('Page.navigate', { url: `${baseUrl}/` });
    await waitFor(
      `document.querySelector('#view canvas') && document.getElementById('log').textContent.includes('Welcome to PitCraft') && document.getElementById('s-budget').textContent.includes('$')`,
      'Three.js canvas and initial state load',
      20000
    );
    await sleep(300);
    // Reset to a clean bare-ground world via File -> New / Reset Mine menu
    await clickEl('#menu-file-btn');
    await clickEl('#btn-reset');
    await sleep(400);
    assert(await cdp.evalJS(`document.getElementById('save-panel').hidden`), 'Expected #save-panel to remain hidden after reset');
    await checkNoTopbarOverlap('initial-load');

    // Test panel collapse & expand on Tools, Dashboard, Console
    for (const pid of ['toolbar', 'stats', 'console']) {
      const hBefore = await cdp.evalJS(`document.getElementById('${pid}').getBoundingClientRect().height`);
      await clickEl(`[data-collapse="${pid}"]`);
      await sleep(120);
      const hAfter = await cdp.evalJS(`document.getElementById('${pid}').getBoundingClientRect().height`);
      assert(hAfter < hBefore * 0.6, `Expected #${pid} to collapse (${hBefore} -> ${hAfter})`);
      await clickEl(`[data-collapse="${pid}"]`);
      await sleep(120);
    }

    // ------------------------------------------------------------------ 2. Exploration Drilling + Core Log + Subsurface 3D
    step(2, 'Drill exploration grid via Explore menu + canvas drag, open Core Log and Subsurface 3D');
    await clickEl('#menu-explore-btn');
    await clickEl('.tool-btn[data-tool="drill_grid"]');
    await checkNoTopbarOverlap('drill_grid-tool');
    await dragWorldRect(150, 150, 240, 230);
    await waitFor(`document.getElementById('chk-seq-drill').classList.contains('done')`, 'Step 1 drill readiness checked');
    const stAfterDrill = await getState();
    assert(stAfterDrill.stats.drillholes >= 4, `Expected >= 4 drillholes, got ${stAfterDrill.stats.drillholes}`);

    await clickEl('#btn-corelog');
    await waitFor(`!document.getElementById('corelog-panel').hidden`, 'Core Log panel visible');
    await checkNoTopbarOverlap('corelog-open');
    const coreText = await cdp.evalJS(`document.getElementById('core-intervals').textContent`);
    assert(coreText.includes('OVB') || coreText.includes('OXD') || coreText.includes('SUL'),
      `Core Log missing geological strata badges: ${coreText.slice(0, 80)}`);
    await clickEl('#btn-corelog-close');

    await clickEl('#btn-subsurface');
    await waitFor(
      `!document.getElementById('subsurface-panel').hidden && document.getElementById('sub-tonnes').textContent !== '–'`,
      'Subsurface 3D interpolated orebody loaded'
    );
    await checkNoTopbarOverlap('subsurface-open');
    await snap('01-subsurface-3d.png');
    await clickEl('#btn-sub-close');

    // Collapse console while placing facilities so the full lower 3D map is unobstructed
    await clickEl('[data-collapse="console"]');
    await sleep(120);

    // ------------------------------------------------------------------ 3. Build Pit
    step(3, 'Draw Pit on 3D map, verify FoS banner, confirm, and check auto-return to Orbit');
    await clickEl('.tool-btn[data-tool="pit"]');
    await checkNoTopbarOverlap('pit-tool');
    await dragWorldRect(165, 165, 235, 230);
    const pitPendingTxt = await confirmPending('FoS');
    assert(pitPendingTxt.includes('SAFE'), `Expected SAFE FoS on default 20m pit, got: ${pitPendingTxt}`);
    const orbitActive = await cdp.evalJS(`document.querySelector('.tool-btn[data-tool="orbit"]').classList.contains('active')`);
    assert(orbitActive, 'Expected toolbar to auto-return to Orbit mode after confirming Pit');
    const fosHud = await cdp.evalJS(`document.getElementById('s-pit-fos').textContent`);
    assert(fosHud.includes('SAFE'), `Expected Wall stability HUD to show SAFE, got: ${fosHud}`);

    // ------------------------------------------------------------------ 4. Topsoil Pile + Road -> Strip Topsoil
    step(4, 'Build Topsoil Pile + connecting Haul Road and Strip Topsoil');
    await clickEl('.tool-btn[data-tool="topsoil"]');
    await dragWorldRect(175, 95, 225, 135);
    await confirmPending('topsoil');

    await clickEl('.tool-btn[data-tool="road"]');
    await clickWorld(200, 160);
    await clickWorld(200, 140);
    await clickEl('#btn-road-finish');
    await confirmPending('haul road');

    await waitFor(`document.getElementById('chk-seq-topsoil-fac').classList.contains('done')`, 'Mine Sequence step 2 done');
    await clickEl('#btn-strip-topsoil');
    await sleep(300);
    await clickEl('#btn-play'); // Pause live stripping before skipping ahead
    await cdp.evalJS(`(() => {
      const sel = document.getElementById('sel-skip');
      sel.value = '6 h';
      sel.dispatchEvent(new Event('change', { bubbles: true }));
    })()`);
    await waitFor(`!document.getElementById('sel-skip').disabled && document.getElementById('sel-skip').value === ''`, 'Skip 6h topsoil strip', 25000);
    await waitFor(`document.getElementById('chk-seq-topsoil-strip').classList.contains('done')`, 'Mine Sequence step 3 done');

    // ------------------------------------------------------------------ 5. Waste Dump + Road -> Free-Dig OB
    step(5, 'Build Waste Dump + connecting Haul Road and release Free-Dig Overburden');
    await clickEl('.tool-btn[data-tool="dump"]');
    await dragWorldRect(285, 240, 345, 295);
    await confirmPending('dump');

    await clickEl('.tool-btn[data-tool="road"]');
    await clickWorld(240, 198);
    await clickWorld(265, 230);
    await clickWorld(285, 260);
    await clickEl('#btn-road-finish');
    await confirmPending('haul road');

    await clickEl('#btn-strip-ob');
    await waitFor(`document.getElementById('chk-seq-ob').classList.contains('done')`, 'Mine Sequence step 4 done');

    // ------------------------------------------------------------------ 6. Ore Stockpile, PAF Dump, Roads, Plant, TSF
    step(6, 'Build Ore Stockpile, PAF Dump, Haul Roads, Processing Plant, and TSF');
    console.log('   6a. Ore Stockpile');
    await clickEl('.tool-btn[data-tool="stockpile"]');
    await dragWorldRect(285, 155, 345, 210);
    await confirmPending('ore stockpile');

    console.log('   6b. PAF Dump');
    await clickEl('.tool-btn[data-tool="paf_dump"]');
    await dragWorldRect(285, 85, 340, 130);
    await confirmPending('PAF');

    console.log('   6c. Road -> Ore Stockpile');
    await clickEl('.tool-btn[data-tool="road"]');
    await clickWorld(240, 198);
    await clickWorld(265, 180);
    await clickWorld(285, 180);
    await clickEl('#btn-road-finish');
    await confirmPending('haul road');

    console.log('   6d. Road -> PAF Dump');
    await clickEl('.tool-btn[data-tool="road"]');
    await clickWorld(265, 180);
    await clickWorld(265, 110);
    await clickWorld(285, 110);
    await clickEl('#btn-road-finish');
    await confirmPending('haul road');

    console.log('   6e. Processing Plant');
    await clickEl('.tool-btn[data-tool="plant"]');
    await dragWorldRect(190, 260, 245, 300);
    await confirmPending('plant');

    console.log('   6f. TSF (Tailings)');
    await clickEl('.tool-btn[data-tool="tsf"]');
    await dragWorldRect(105, 255, 175, 315);
    await confirmPending('TSF');

    // Re-expand console for the final run/assertions
    await clickEl('[data-collapse="console"]');
    await sleep(120);

    // ------------------------------------------------------------------ 7. Assign Fleet & Verify Plant Gating (Conveyor + Pipeline)
    step(7, 'Assign fleet and verify Ore Conveyor & Slurry Pipeline physical gating');
    await clickEl('.tool-btn[data-tool="assign"]');
    await checkNoTopbarOverlap('assign-tool');
    await clickEl('#btn-assign-go');
    await waitFor(`document.getElementById('chk-seq-assign').classList.contains('done')`, 'Mine Sequence step 5 done');
    await clickEl('#btn-tool-close');

    const skipAhead = async (spec) => {
      await waitFor(`!document.getElementById('sel-skip')?.disabled`, 'Skip dropdown ready');
      await cdp.evalJS(`(() => {
        const sel = document.getElementById('sel-skip');
        sel.value = ${JSON.stringify(spec)};
        sel.dispatchEvent(new Event('change', { bubbles: true }));
      })()`);
      await waitFor(`!document.getElementById('sel-skip')?.disabled && document.getElementById('sel-skip').value === ''`,
        `Skip ${spec} completed`, 25000);
    };

    // Skip +1h BEFORE conveyor -> plant must be gated on Ore Conveyor
    await skipAhead('1 h');
    await waitFor(`document.getElementById('s-plant-state').textContent.includes('needs Ore Conveyor')`,
      'Plant reports needs Ore Conveyor');
    let stGate = await getState();
    assert(stGate.stats.ore_processed_t === 0, `Plant should process 0 t without conveyor, got ${stGate.stats.ore_processed_t}`);

    // Build Ore Conveyor via GUI Auto-route
    await clickEl('.tool-btn[data-tool="conveyor"]');
    await clickEl('#btn-link-autoroute');
    await confirmPending('Ore Conveyor');

    // Skip +1h BEFORE slurry pipeline -> CIL plant must be gated on Slurry Pipe
    await skipAhead('1 h');
    await waitFor(`document.getElementById('s-plant-state').textContent.includes('needs Slurry Pipe')`,
      'Plant reports needs Slurry Pipe');
    stGate = await getState();
    assert(stGate.stats.ore_processed_t === 0, `Plant should process 0 t without slurry pipeline, got ${stGate.stats.ore_processed_t}`);

    // Build Slurry & Reclaim Pipeline via GUI Auto-route
    await clickEl('.tool-btn[data-tool="pipeline"]');
    await clickEl('#btn-link-autoroute');
    await confirmPending('Slurry & Reclaim Pipe');
    await waitFor(`document.getElementById('chk-seq-process').classList.contains('done')`, 'Mine Sequence step 6 done');

    // ------------------------------------------------------------------ 8. Run Live + Skip +1d + Capital Improvements
    step(8, 'Run live playback, leap +1d, invest in Capital Improvements, leap +1d, verify balances');
    await clickEl('#btn-play'); // Start live simulation
    await sleep(1500);          // Let live Three.js excavator/truck animation run
    await clickEl('#btn-play'); // Pause before time skip

    // Leap +1d (twice so pit reaches mineralized ore bench & plant runs full shifts)
    await skipAhead('1 d');
    await waitFor(`document.getElementById('clock').textContent.includes('Day 2')`, 'Clock advanced to Day 2');
    await skipAhead('1 d');
    await waitFor(`document.getElementById('clock').textContent.includes('Day 3')`, 'Clock advanced to Day 3');

    const stDay3 = await getState();
    assert(stDay3.stats.tonnes_dug > 20000, `Expected >20,000 t dug by Day 3, got ${stDay3.stats.tonnes_dug}`);
    assert(stDay3.stats.ore_processed_t > 0, `Expected ore milled > 0 t once conveyor+pipeline built, got ${stDay3.stats.ore_processed_t}`);
    assert(stDay3.stats.gold_recovered_oz > 0, `Expected gold poured > 0 oz, got ${stDay3.stats.gold_recovered_oz}`);
    assert(stDay3.stats.tsf_solids_t > 0, `Expected TSF solids > 0 t, got ${stDay3.stats.tsf_solids_t}`);
    assert(stDay3.stats.revenue_usd > 0, `Expected revenue > $0, got ${stDay3.stats.revenue_usd}`);

    // Capital Improvements via GUI buttons
    await clickEl('#btn-buy-excavator');
    await waitFor(`document.getElementById('s-ex-count').textContent === '2'`, '2nd excavator purchased');
    const fleetHtml = await cdp.evalJS(`document.getElementById('fleet').textContent`);
    assert(fleetHtml.includes('EX2'), `Expected EX2 in fleet list, got: ${fleetHtml}`);

    const trucksBefore = Number(await cdp.evalJS(`document.getElementById('s-truck-count').textContent`));
    await clickEl('#btn-buy-truck');
    await waitFor(`Number(document.getElementById('s-truck-count').textContent) === ${trucksBefore + 1}`, 'Extra haul truck purchased');

    await clickEl('#btn-buy-bucket');
    await waitFor(`document.getElementById('s-bucket-tier').textContent === 'T1'`, 'Bucket upgraded to T1');

    const rateBefore = stDay3.stats.plant_rate_tpd;
    await clickEl('#btn-buy-plant-exp');
    await waitFor(
      `document.getElementById('s-plant-state').textContent.includes('${Math.round(rateBefore + 2000).toLocaleString()}')`,
      'Plant expanded by +2,000 t/d'
    );

    // Run live briefly with 2 parallel excavators, then leap another +1d
    await clickEl('#btn-play');
    await sleep(1200);
    await snap('02-running-two-excavators.png');
    await clickEl('#btn-play');

    await skipAhead('1 d');
    await waitFor(`document.getElementById('clock').textContent.includes('Day 4')`, 'Clock advanced to Day 4');
    await checkNoTopbarOverlap('final-state');
    await snap('03-final-mine.png');

    const stFinal = await getState();
    assert(Math.abs(stFinal.stats.mass_balance_error_t) < 1e-3, `Mass balance error: ${stFinal.stats.mass_balance_error_t}`);
    assert(Math.abs(stFinal.stats.gold_balance_error_g) < 1e-3, `Gold balance error: ${stFinal.stats.gold_balance_error_g}`);
    assert(Math.abs(stFinal.stats.water_balance_error_m3) < 1e-2, `Water balance error: ${stFinal.stats.water_balance_error_m3}`);
    assert(stFinal.stats.excavators === 2, `Expected 2 excavators, got ${stFinal.stats.excavators}`);
    assert(stFinal.stats.equipment_capex_usd > 4_000_000, `Expected >$4M equipment CAPEX, got ${stFinal.stats.equipment_capex_usd}`);
    assert(errors.length === 0, `Browser JS/API errors detected:\n  - ${errors.join('\n  - ')}`);

    console.log('\n✅ E2E GUI TEST PASSED ALL 8 STAGES WITH ZERO ERRORS!');
    console.log(
      `   Summary @ Day 4: dug=${Math.round(stFinal.stats.tonnes_dug).toLocaleString()} t | ` +
      `milled=${Math.round(stFinal.stats.ore_processed_t).toLocaleString()} t | ` +
      `poured=${stFinal.stats.gold_recovered_oz.toFixed(1)} oz | ` +
      `TSF=${Math.round(stFinal.stats.tsf_solids_t).toLocaleString()} t | ` +
      `CAPEX=$${Math.round(stFinal.stats.capex_usd).toLocaleString()} | ` +
      `cash=$${Math.round(stFinal.stats.cash_balance_usd).toLocaleString()}`
    );
  } finally {
    cdp.close();
    chrome.proc.kill('SIGKILL');
    fs.rmSync(chrome.userDataDir, { recursive: true, force: true });
    if (server) server.proc.kill('SIGKILL');
  }
}

main().catch((err) => {
  console.error('\n❌ E2E GUI TEST FAILED:\n', err.stack || err.message);
  process.exit(1);
});

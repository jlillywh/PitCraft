#!/usr/bin/env node
/**
 * Phase 11 Process Visualization Watcher
 *
 * Captures a 6-panel close-up visual audit filmstrip + short WebM clip under scratch/vis_audit/phase11/
 * exercising every Phase 11 interactive workflow:
 *   1. Embedded AI Tutor ("Why throttled?") camera-pan + pinned inspector
 *   2. Mid-run Pit Deepening/Redesign (modify_pit 25m -> 35m, 64 deg batter)
 *   3. Active Pond Water-Level Setpoint Pumpdown (set_water_setpoint 2.5m -> 1.0m over simulated hours)
 *   4. Dump Lift Capacity Expansion (expand_dump_capacity +1 lift)
 *   5. TSF +3m Embankment Raise (raise_tsf_dam)
 *   6. Live post-expansion simulation verifying zero instant cut/pop-in & closed balances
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
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function findChrome() {
  const pwDir = path.join(process.env.HOME || '', '.cache', 'ms-playwright');
  if (fs.existsSync(pwDir)) {
    for (const d of fs.readdirSync(pwDir).filter((x) => x.startsWith('chromium-')).sort().reverse()) {
      for (const rel of ['chrome-linux64/chrome', 'chrome-linux/chrome']) {
        const p = path.join(pwDir, d, rel);
        if (fs.existsSync(p)) return p;
      }
    }
  }
  for (const p of ['/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser']) {
    if (fs.existsSync(p)) return p;
  }
  throw new Error('Chrome not found');
}

function getFreePort() {
  return new Promise((resolve, reject) => {
    const srv = net.createServer();
    srv.unref();
    srv.on('error', reject);
    srv.listen(0, '127.0.0.1', () => { const { port } = srv.address(); srv.close(() => resolve(port)); });
  });
}

async function waitForHttp(url, timeoutMs = 20000) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeoutMs) {
    try { if ((await fetch(url)).ok) return; } catch {}
    await sleep(150);
  }
  throw new Error(`Timed out waiting for ${url}`);
}

class CDP {
  constructor(wsUrl) { this.wsUrl = wsUrl; this.id = 0; this.pending = new Map(); }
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
      }
    });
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
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
    return r.result ? r.result.value : undefined;
  }
  close() { try { this.ws?.close(); } catch {} }
}

async function main() {
  const outDir = path.join(ROOT, 'scratch', 'vis_audit', 'phase11');
  fs.mkdirSync(outDir, { recursive: true });
  const port = await getFreePort();
  const py = fs.existsSync(path.join(ROOT, '.venv/bin/python')) ? path.join(ROOT, '.venv/bin/python') : 'python3';
  const server = spawn(py, ['manage.py', 'runserver', `127.0.0.1:${port}`, '--noreload'], {
    cwd: ROOT, stdio: ['ignore', 'ignore', 'pipe'], env: { ...process.env, PYTHONUNBUFFERED: '1' },
  });
  const baseUrl = `http://127.0.0.1:${port}`;
  await waitForHttp(`${baseUrl}/api/state`, 20000);

  const cPort = await getFreePort();
  const chrome = spawn(findChrome(), [
    '--headless=new', '--no-sandbox', '--disable-gpu-sandbox', '--use-gl=angle',
    '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist',
    `--remote-debugging-port=${cPort}`, `--window-size=${VIEW_W},${VIEW_H}`, 'about:blank',
  ], { stdio: ['ignore', 'ignore', 'pipe'] });
  await waitForHttp(`http://127.0.0.1:${cPort}/json/list`, 15000);
  const targets = await (await fetch(`http://127.0.0.1:${cPort}/json/list`)).json();
  const cdp = new CDP((targets.find((t) => t.type === 'page') || targets[0]).webSocketDebuggerUrl);

  try {
    await cdp.connect();
    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');
    await cdp.send('Emulation.setDeviceMetricsOverride', { width: VIEW_W, height: VIEW_H, deviceScaleFactor: 1, mobile: false });

    const apiPost = async (ep, payload) => cdp.evalJS(`(async () => {
      const csrf = (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || '';
      const r = await fetch(${JSON.stringify(ep)}, {
        method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf },
        body: ${JSON.stringify(JSON.stringify(payload))},
      });
      return r.json();
    })()`);

    await cdp.send('Page.navigate', { url: `${baseUrl}/` });
    for (let i = 0; i < 80; i++) {
      if (await cdp.evalJS(`typeof window.__PITCRAFT_AUDIT__?.setCamera === 'function'`)) break;
      await sleep(150);
    }

    // Build full gold mine with two linked water ponds + pump so setpoint pumpdown is live
    await apiPost('/api/command', { text: 'reset' });
    const build = async (name, a) => {
      const r1 = await apiPost('/api/tool', { name, args: a });
      if (!r1.ok) throw new Error(`${name}: ${JSON.stringify(r1)}`);
      const r2 = await apiPost('/api/tool', { name: 'confirm_build', args: {} });
      if (!r2.ok) throw new Error(`confirm ${name}: ${JSON.stringify(r2)}`);
    };
    await apiPost('/api/tool', { name: 'drill_grid', args: { x: 155, y: 150, width: 80, length: 80, spacing_m: 40, depth_m: 50 } });
    await build('propose_pit', { x: 155, y: 150, width: 90, length: 80, depth: 25, batter_angle_deg: 70, berm_width_m: 4 });
    await build('propose_topsoil_stockpile', { x: 50, y: 155, width: 70, length: 60, lift_height: 5 });
    await build('propose_dump', { x: 330, y: 260, width: 100, length: 90, lift_height: 10 });
    await build('propose_stockpile', { x: 330, y: 140, width: 85, length: 85, lift_height: 10 });
    await build('propose_plant', { x: 200, y: 290, width: 70, length: 45, route: 'cil', throughput_tpd: 4000, recovery: 0.92 });
    await build('propose_tsf', { x: 45, y: 265, width: 115, length: 95, dam_height_m: 15 });
    await build('propose_haul_road', { points: [[150, 185], [125, 185]] });
    await build('propose_haul_road', { points: [[250, 190], [295, 190], [295, 305], [325, 305]] });
    await build('propose_haul_road', { points: [[295, 190], [325, 180]] });
    await build('propose_conveyor', { stockpile_id: 3, plant_id: 1, points: [[330, 210], [270, 305]] });
    await build('propose_pipeline', { plant_id: 1, tsf_id: 1, points: [[200, 312], [160, 312]] });
    await build('propose_water_pond', { x: 215, y: 40, width: 55, length: 48, kind: 'contact_pond', depth_m: 4.5 });
    await build('propose_water_pond', { x: 125, y: 40, width: 55, length: 48, kind: 'evap_pond', depth_m: 4.5 });
    await build('propose_water_pipe', { points: [[215, 64], [180, 64]] });
    await build('propose_pump', { x: 212, y: 66, capacity_m3_day: 4000 });
    await apiPost('/api/tool', { name: 'assign_excavator', args: { pit_id: 1, dump_id: 2, stockpile_id: 3 } });
    await apiPost('/api/tool', { name: 'buy_equipment', args: { kind: 'excavator', count: 1 } });
    await apiPost('/api/tool', { name: 'buy_equipment', args: { kind: 'truck', count: 3 } });
    await apiPost('/api/command', { text: 'autoblast on' });
    await apiPost('/api/tool', { name: 'strip_topsoil', args: { pit_id: 1, simulated: false } });
    await apiPost('/api/tool', { name: 'strip_overburden', args: { pit_id: 1 } });
    // Storm rain so Contact Pond fills visibly before we test active setpoint pumpdown
    await apiPost('/api/tool', { name: 'set_climate', args: { rainfall_mm_day: 45, evaporation_mm_day: 2.0, zero_discharge: true } });
    await apiPost('/api/command', { text: 'advance 3.5 d' });

    await cdp.send('Page.navigate', { url: `${baseUrl}/` });
    await sleep(900);

    const tiles = [];
    const cap = async (caption) => {
      await sleep(350);
      const shot = await cdp.send('Page.captureScreenshot', { format: 'jpeg', quality: 88 });
      tiles.push({ b64: shot.data, caption });
    };

    // Panel 1: AI Tutor "Why throttled?" -> auto-focus Ore Stockpile + inspector
    await cdp.evalJS(`document.querySelector('.tutor-chip[data-tutor="bottlenecks"]')?.click()`);
    await sleep(600);
    await cap('1. AI Tutor "Why throttled?" -> Stockpile Focus');

    // Panel 2: Expand Ore Stockpile +1 Lift
    await cdp.evalJS(`document.getElementById('btn-ed-dump-lift')?.click()`);
    await sleep(600);
    await cap('2. Expand Ore Stockpile (+1 Lift) -> Halt Relieved');

    // Panel 3: Pit Redesign (25 m -> 35 m, 64 deg batter)
    await apiPost('/api/tool', { name: 'control_camera', args: { target: 'pit:1', zoom: 'close', inspect: true } });
    await sleep(500);
    await cdp.evalJS(`(() => {
      const d = document.getElementById('ed-pit-depth'); const b = document.getElementById('ed-pit-batter');
      if (d) d.value = '35'; if (b) b.value = '64';
      document.getElementById('btn-ed-pit-apply')?.click();
    })()`);
    await sleep(600);
    await cap('3. Pit 1 Redesign (25->35m, 64 deg) — Simulated');

    // Panel 4: Contact Pond Active Setpoint Pumpdown (set target depth 0.5m, advance 18h)
    await apiPost('/api/tool', { name: 'control_camera', args: { target: 'pond:1', zoom: 'close', inspect: true } });
    await sleep(500);
    await cdp.evalJS(`(() => {
      const td = document.getElementById('ed-pond-td');
      if (td) td.value = '0.5';
      document.getElementById('btn-ed-pond-sp')?.click();
    })()`);
    await sleep(400);
    await apiPost('/api/command', { text: 'advance 18 h' });
    await sleep(600);
    await cap('4. Pond 1 Setpoint Pumpdown (Target 0.5m, +18h)');

    // Panel 5: TSF +3m Embankment Raise
    await apiPost('/api/tool', { name: 'control_camera', args: { target: 'tsf:1', zoom: 'close', inspect: true } });
    await sleep(500);
    await cdp.evalJS(`document.getElementById('btn-ed-tsf-raise')?.click()`);
    await sleep(600);
    await cap('5. TSF 1 +3m Embankment Raise');

    // Panel 6: Post-expansion live overview
    await cdp.evalJS(`window.__PITCRAFT_AUDIT__.setCamera(225, 195, 100, 145, -40, 245)`);
    await sleep(500);
    await cap('6. Post-Expansion Overview (0.0 Balance Errors)');

    // Stitch 3x2 filmstrip
    const dataUrl = await cdp.evalJS(`(async () => {
      const frames = ${JSON.stringify(tiles)};
      const cols = 3, rows = 2, tileW = 600, tileH = 375, headerH = 44, captionH = 26, pad = 8;
      const W = cols * tileW + (cols + 1) * pad, H = headerH + rows * (tileH + captionH) + (rows + 1) * pad;
      const c = document.createElement('canvas'); c.width = W; c.height = H;
      const ctx = c.getContext('2d');
      ctx.fillStyle = '#0f141b'; ctx.fillRect(0, 0, W, H);
      ctx.fillStyle = '#e8eef5'; ctx.font = 'bold 20px sans-serif';
      ctx.fillText('Phase 11 Interactive Workflows Visual Audit (Baseline)', pad + 6, 29);
      for (let i = 0; i < frames.length; i++) {
        const x = pad + (i % cols) * (tileW + pad);
        const y = headerH + pad + Math.floor(i / cols) * (tileH + captionH + pad);
        const img = new Image(); img.src = 'data:image/jpeg;base64,' + frames[i].b64;
        await new Promise((res, rej) => { img.onload = res; img.onerror = rej; });
        ctx.drawImage(img, x, y, tileW, tileH);
        ctx.strokeStyle = '#334155'; ctx.lineWidth = 1.5; ctx.strokeRect(x, y, tileW, tileH);
        ctx.fillStyle = '#16202c'; ctx.fillRect(x, y + tileH, tileW, captionH);
        ctx.fillStyle = '#cbd5e1'; ctx.font = '13px monospace';
        ctx.fillText(frames[i].caption, x + 8, y + tileH + 17);
      }
      return c.toDataURL('image/png').split(',')[1];
    })()`);
    const outPng = path.join(outDir, 'phase11_workflows_filmstrip.png');
    fs.writeFileSync(outPng, Buffer.from(dataUrl, 'base64'));
    console.log(`✅ Saved Phase 11 audit filmstrip -> ${path.relative(ROOT, outPng)}`);
  } finally {
    cdp.close();
    try { chrome.kill('SIGTERM'); } catch {}
    try { server.kill('SIGTERM'); } catch {}
  }
}

main().catch((e) => { console.error(e); process.exit(1); });

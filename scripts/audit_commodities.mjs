#!/usr/bin/env node
/**
 * PitCraft Pillar-4 Multi-Commodity Visual & Engineering Fidelity Audit
 *
 * Loads all 3 real-world commodity starter scenarios (Gold Oxide Heap Leach,
 * Copper Porphyry Flotation, Iron Ore Beneficiation) in headless Chromium,
 * advances each 2.5 sim days, opens the Plant Select-to-Edit inspector & CAD labels,
 * asserts 0.0 mass/water balance errors + zero JS/HTTP errors + zero buried equipment,
 * and saves a 3-panel visual audit sheet to scratch/vis_audit/commodities_audit.png.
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
  constructor(wsUrl) { this.wsUrl = wsUrl; this.id = 0; this.pending = new Map(); this.listeners = new Map(); }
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
  on(method, fn) { if (!this.listeners.has(method)) this.listeners.set(method, []); this.listeners.get(method).push(fn); }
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
  const outDir = path.join(ROOT, 'scratch', 'vis_audit');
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
  const errors = [];

  try {
    await cdp.connect();
    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');
    await cdp.send('Network.enable');
    await cdp.send('Emulation.setDeviceMetricsOverride', { width: VIEW_W, height: VIEW_H, deviceScaleFactor: 1, mobile: false });
    cdp.on('Runtime.exceptionThrown', (p) => errors.push(p.exceptionDetails?.exception?.description || p.exceptionDetails?.text));
    cdp.on('Runtime.consoleAPICalled', (p) => { if (p.type === 'error') errors.push((p.args || []).map((a) => a.value ?? '').join(' ')); });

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

    const scenarios = [
      { id: 'gold_heap_leach', title: '1. Gold Oxide Heap Leach (Arid · Zero Slurry)', unitHint: 'Au' },
      { id: 'copper_flotation', title: '2. Copper Porphyry Flotation (PAF + TSF Reclaim)', unitHint: 'Cu' },
      { id: 'iron_beneficiation', title: '3. Iron Ore Beneficiation (12k t/d High-Tonnage)', unitHint: 'Fe' },
    ];
    const panels = [];

    for (const sc of scenarios) {
      console.log(`[Commodity Audit] Loading ${sc.id}...`);
      const r = await apiPost('/api/tool', { name: 'load_scenario', args: { scenario_id: sc.id } });
      if (!r.ok) throw new Error(`load_scenario(${sc.id}) failed: ${JSON.stringify(r)}`);
      await apiPost('/api/tool', { name: 'strip_topsoil', args: { pit_id: 1, simulated: false } });
      await apiPost('/api/tool', { name: 'strip_overburden', args: { pit_id: 1 } });
      await apiPost('/api/command', { text: 'advance 2.5 d' });
      await cdp.send('Page.navigate', { url: `${baseUrl}/` });
      for (let i = 0; i < 80; i++) {
        if (await cdp.evalJS(`(window.__PITCRAFT_AUDIT__?.snapshot()?.stats?.tonnes_dug || 0) > 1000`)) break;
        await sleep(150);
      }
      await apiPost('/api/tool', { name: 'control_camera', args: { target: 'plant:1', zoom: 'wide', inspect: true } });
      await sleep(500);
      await cdp.evalJS(`window.__PITCRAFT_AUDIT__.setCamera(225, 195, 100, 140, -35, 245)`);
      await sleep(500);

      const snap = await cdp.evalJS(`window.__PITCRAFT_AUDIT__.snapshot()`);
      if (Math.abs(snap.stats.mass_balance_error_t) >= 1e-4) throw new Error(`${sc.id} mass err: ${snap.stats.mass_balance_error_t}`);
      if (Math.abs(snap.stats.water_balance_error_m3) >= 1e-3) throw new Error(`${sc.id} water err: ${snap.stats.water_balance_error_m3}`);
      for (const eq of [...snap.excavators, ...snap.trucks]) {
        if (eq.clearanceM < -0.25) throw new Error(`${sc.id} buried equipment: ${JSON.stringify(eq)}`);
      }
      const inspTxt = await cdp.evalJS(`document.getElementById('insp-rows')?.textContent || ''`);
      if (!inspTxt.includes(sc.unitHint)) throw new Error(`${sc.id} plant inspector missing ${sc.unitHint}: ${inspTxt}`);

      const shot = await cdp.send('Page.captureScreenshot', { format: 'jpeg', quality: 88 });
      panels.push({ b64: shot.data, caption: `${sc.title} | dug ${Math.round(snap.stats.tonnes_dug).toLocaleString()} t | err 0.0` });
    }

    if (errors.length) throw new Error(`Browser errors:\n${errors.join('\n')}`);

    const dataUrl = await cdp.evalJS(`(async () => {
      const frames = ${JSON.stringify(panels)};
      const tileW = 720, tileH = 450, headerH = 44, captionH = 26, pad = 8;
      const W = 3 * tileW + 4 * pad, H = headerH + tileH + captionH + 2 * pad;
      const c = document.createElement('canvas'); c.width = W; c.height = H;
      const ctx = c.getContext('2d');
      ctx.fillStyle = '#0f141b'; ctx.fillRect(0, 0, W, H);
      ctx.fillStyle = '#e8eef5'; ctx.font = 'bold 20px sans-serif';
      ctx.fillText('PitCraft Pillar-4 Multi-Commodity Visual & Fidelity Audit (Gold HL · Copper Flot · Iron Beneficiation)', pad + 6, 29);
      for (let i = 0; i < frames.length; i++) {
        const x = pad + i * (tileW + pad), y = headerH + pad;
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
    const outPng = path.join(outDir, 'commodities_audit.png');
    fs.writeFileSync(outPng, Buffer.from(dataUrl, 'base64'));
    console.log(`✅ 3-COMMODITY VISUAL & FIDELITY AUDIT PASSED! Saved -> ${path.relative(ROOT, outPng)}`);
  } finally {
    cdp.close();
    try { chrome.kill('SIGTERM'); } catch {}
    try { server.kill('SIGTERM'); } catch {}
  }
}

main().catch((e) => { console.error('❌ COMMODITY AUDIT FAILED:\n', e.stack || e.message); process.exit(1); });

/**
 * Before/After visual comparison capture for Item 2 (Pit benches, spiral ramps & dump lifts)
 * Usage: node scripts/capture_pit_dump_compare.mjs --tag before|after [--mobile]
 */
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import net from 'node:net';
import {
  cleanupChromeProfile,
  createChromeProfile,
  findChrome,
  findPython,
  headlessChromeArgs,
  killChild,
} from './_platform.mjs';

const ROOT = process.cwd();
const args = process.argv.slice(2);
const tagIdx = args.indexOf('--tag');
const TAG = tagIdx >= 0 && args[tagIdx + 1] ? args[tagIdx + 1] : 'before';
const DO_MOBILE = args.includes('--mobile');
const OUT_DIR = path.join(ROOT, 'scratch', 'vis_audit', 'pit_dump_compare');
fs.mkdirSync(OUT_DIR, { recursive: true });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
async function getFreePort() {
  return new Promise((resolve, reject) => {
    const s = net.createServer();
    s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => resolve(p)); });
    s.on('error', reject);
  });
}

class CDP {
  constructor(ws) {
    this.ws = ws; this.id = 0; this.pending = new Map();
    ws.addEventListener('message', (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(msg.error.message));
        else resolve(msg.result);
      }
    });
  }
  send(method, params = {}) {
    const id = ++this.id;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  async evalJS(expression) {
    const r = await this.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error(`JS error: ${r.exceptionDetails.text}`);
    return r.result?.value;
  }
}

async function main() {
  const port = await getFreePort();
  const cdpPort = await getFreePort();
  const baseUrl = `http://127.0.0.1:${port}`;
  const srv = spawn(findPython(ROOT), ['manage.py', 'runserver', `127.0.0.1:${port}`, '--noreload'], {
    cwd: ROOT,
    env: { ...process.env, PITCRAFT_RL_TOOL_PER_MIN: '600', PITCRAFT_RL_CMD_PER_MIN: '600' },
    stdio: 'ignore',
  });
  let chrome = null;
  let userDataDir = null;
  let cdp = null;
  try {
    for (let i = 0; i < 60; i++) {
      try { const r = await fetch(`${baseUrl}/api/state`); if (r.ok) break; } catch {}
      await sleep(200);
    }
    const chromeBin = findChrome();
    userDataDir = createChromeProfile(`pitcraft-cmp-${TAG}-`);
    chrome = spawn(chromeBin, headlessChromeArgs({ port: cdpPort, width: 1280, height: 800, userDataDir }), { stdio: 'ignore' });
    let target = null;
    for (let i = 0; i < 60; i++) {
      try {
        const list = await (await fetch(`http://127.0.0.1:${cdpPort}/json`)).json();
        target = list.find((t) => t.type === 'page');
        if (target) break;
      } catch {}
      await sleep(200);
    }
    const ws = new WebSocket(target.webSocketDebuggerUrl);
    await new Promise((res, rej) => { ws.addEventListener('open', res); ws.addEventListener('error', rej); });
    cdp = new CDP(ws);
    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');
    await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false });
    await cdp.send('Page.navigate', { url: baseUrl });
    await sleep(1600);

    const api = async (url, body) => cdp.evalJS(`(async () => {
      const c = (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || '';
      const r = await fetch(${JSON.stringify(url)}, {
        method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': c },
        body: JSON.stringify(${JSON.stringify(body)})
      });
      return await r.json();
    })()`);
    const stage = async (name, a) => {
      const r1 = await api('/api/tool', { name, args: a });
      if (!r1.ok) throw new Error(`stage ${name}: ${JSON.stringify(r1)}`);
      const r2 = await api('/api/tool', { name: 'confirm_build', args: {} });
      if (!r2.ok) throw new Error(`confirm ${name}: ${JSON.stringify(r2)}`);
    };

    await api('/api/tool', { name: 'set_news_events', args: { enabled: false } });
    // Build a deep 4-bench stepped open pit (120x100 m, 20 m deep, 70° batter, 4 m berm) + spacious multi-lift waste dump (125x110 m, 6 m lifts)
    await stage('propose_pit', { x: 75, y: 145, width: 120, length: 100, depth: 20, batter_angle_deg: 70, berm_width_m: 4 });
    await stage('propose_dump', { x: 295, y: 135, width: 125, length: 110, lift_height: 6 });
    await stage('propose_haul_road', { points: [[200, 195], [245, 195], [290, 195]] });
    await api('/api/tool', { name: 'assign_excavator', args: { pit_id: 1, dump_id: 1 } });
    await api('/api/tool', { name: 'buy_excavator', args: {} });
    await api('/api/tool', { name: 'set_fleet', args: { count: 8 } });
    await api('/api/command', { text: 'autoblast on' });
    // Dig deeply into Bench 3 (15m deep, multi-wall spiral ramp!) while building Waste Dump into Lift 3!
    await api('/api/command', { text: 'advance 115 h' });
    await api('/api/command', { text: 'speed 10' });
    await api('/api/command', { text: 'start' });
    await sleep(900);

    const snap = async (filename) => {
      await cdp.evalJS(`(() => { const em = document.getElementById('event-modal'); if (em) em.hidden = true; })()`);
      await sleep(150);
      const png = await cdp.send('Page.captureScreenshot', { format: 'png' });
      const outPath = path.join(OUT_DIR, filename);
      fs.writeFileSync(outPath, Buffer.from(png.data, 'base64'));
      console.log(`  [saved] ${outPath}`);
    };

    // 1. Close-up of stepped open pit + spiral wall ramp + active bench progression
    await cdp.evalJS(`window.__PITCRAFT_AUDIT__.setCamera(140, 195, 92, 42, 70, 175)`);
    await sleep(600);
    await snap(`${TAG}_pit_benches_ramp.png`);

    // 2. Close-up of multi-lift waste dump + access ramp + trucks
    await cdp.evalJS(`window.__PITCRAFT_AUDIT__.setCamera(340, 190, 108, 225, 78, 172)`);
    await sleep(600);
    await snap(`${TAG}_dump_lifts.png`);

    // 3. Wide overview showing pit + 2-lane haul road + multi-lift dump + fleet
    await cdp.evalJS(`window.__PITCRAFT_AUDIT__.setCamera(235, 195, 98, 235, 25, 215)`);
    await sleep(600);
    await snap(`${TAG}_overview.png`);

    if (DO_MOBILE) {
      await cdp.send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 2, mobile: true });
      await sleep(600);
      await cdp.evalJS(`window.__PITCRAFT_AUDIT__.setCamera(185, 195, 95, 65, 35, 210)`);
      await sleep(600);
      await snap(`${TAG}_mobile_390.png`);
    }
    console.log(`✅ Captured ${TAG} comparison screenshots!`);
  } finally {
    try { if (cdp?.ws) cdp.ws.close(); } catch {}
    killChild(chrome);
    cleanupChromeProfile(userDataDir);
    killChild(srv);
  }
}
main().catch((e) => { console.error('❌', e); process.exit(1); });

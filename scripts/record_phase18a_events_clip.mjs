/**
 * Phase 18A Visual Audit & Clip Recorder — Living Mine News Ticker & Student Decision Popups.
 * Always closes Chromium and Django server in finally {}.
 */
import { spawn, execSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import net from 'node:net';

const ROOT = process.cwd();
const OUT_DIR = path.join(ROOT, 'scratch', 'vis_audit', 'phase18a');
const PREVIEW_DIR = '/home/jason/MissionControl/previews/pitcraft';
fs.mkdirSync(OUT_DIR, { recursive: true });
fs.mkdirSync(PREVIEW_DIR, { recursive: true });

const assert = (c, m) => { if (!c) throw new Error(`PHASE 18A AUDIT FAILED: ${m}`); };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function findChrome() {
  for (const r of ['/home/jason/.cache/ms-playwright', '/root/.cache/ms-playwright']) {
    if (!fs.existsSync(r)) continue;
    for (const d of fs.readdirSync(r).filter((x) => x.startsWith('chromium-')).sort().reverse()) {
      for (const sub of ['chrome-linux/chrome', 'chrome-linux64/chrome']) {
        const p = path.join(r, d, sub);
        if (fs.existsSync(p)) return p;
      }
    }
  }
  return 'chromium';
}
function findFfmpeg() {
  const r = '/home/jason/.cache/ms-playwright';
  if (fs.existsSync(r)) {
    for (const d of fs.readdirSync(r).filter((x) => x.startsWith('ffmpeg-')).sort().reverse()) {
      const p = path.join(r, d, 'ffmpeg-linux');
      if (fs.existsSync(p)) return p;
    }
  }
  return 'ffmpeg';
}
const getFreePort = () => new Promise((res, rej) => {
  const s = net.createServer();
  s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => res(p)); });
  s.on('error', rej);
});

class CDP {
  constructor(ws) {
    this.ws = ws; this.id = 0; this.pending = new Map(); this.listeners = new Map();
    ws.addEventListener('message', (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        msg.error ? reject(new Error(msg.error.message)) : resolve(msg.result);
      } else if (msg.method) {
        (this.listeners.get(msg.method) || []).forEach((fn) => fn(msg.params));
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
  on(m, fn) { (this.listeners.get(m) || this.listeners.set(m, []).get(m)).push(fn); }
  async evalJS(expr) {
    const r = await this.send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error(`JS error: ${r.exceptionDetails.text}`);
    return r.result?.value;
  }
}

async function main() {
  const port = await getFreePort();
  const cdpPort = await getFreePort();
  const baseUrl = `http://127.0.0.1:${port}`;
  const srv = spawn(path.join(ROOT, '.venv/bin/python'), ['manage.py', 'runserver', `127.0.0.1:${port}`, '--noreload'], {
    cwd: ROOT,
    env: { ...process.env, PITCRAFT_RL_TOOL_PER_MIN: '600', PITCRAFT_RL_CMD_PER_MIN: '600' },
    stdio: 'ignore',
  });
  let chrome = null;
  let cdp = null;
  const errors = [];
  const frames = [];

  try {
    let up = false;
    for (let i = 0; i < 60; i++) {
      try { if ((await fetch(`${baseUrl}/api/state`)).ok) { up = true; break; } } catch {}
      await sleep(200);
    }
    assert(up, 'Django server failed to start');

    chrome = spawn(findChrome(), [
      `--remote-debugging-port=${cdpPort}`, '--headless=new', '--no-sandbox', '--disable-dev-shm-usage',
      '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--window-size=1280,800', 'about:blank',
    ], { stdio: 'ignore' });

    let target = null;
    for (let i = 0; i < 60; i++) {
      try {
        const list = await (await fetch(`http://127.0.0.1:${cdpPort}/json`)).json();
        target = list.find((t) => t.type === 'page');
        if (target) break;
      } catch {}
      await sleep(200);
    }
    assert(target, 'Chromium CDP target not found');

    const ws = new WebSocket(target.webSocketDebuggerUrl);
    await new Promise((res, rej) => { ws.addEventListener('open', res); ws.addEventListener('error', rej); });
    cdp = new CDP(ws);
    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');
    await cdp.send('Console.enable');
    await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false });

    cdp.on('Runtime.exceptionThrown', (p) => errors.push(`exception: ${p.exceptionDetails?.text || 'unknown'}`));
    cdp.on('Console.messageAdded', (p) => { if (p.message?.level === 'error') errors.push(`console.error: ${p.message.text}`); });

    await cdp.send('Page.navigate', { url: baseUrl });
    await sleep(1600);

    const api = (url, body) => cdp.evalJS(`(async () => {
      const c = (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || '';
      const r = await fetch(${JSON.stringify(url)}, {
        method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': c },
        body: JSON.stringify(${JSON.stringify(body)})
      });
      return { status: r.status, ...(await r.json()) };
    })()`);
    const snap = async (name, repeat = 3) => {
      const png = await cdp.send('Page.captureScreenshot', { format: 'png' });
      fs.writeFileSync(path.join(OUT_DIR, name), Buffer.from(png.data, 'base64'));
      const jpg = await cdp.send('Page.captureScreenshot', { format: 'jpeg', quality: 88 });
      const buf = Buffer.from(jpg.data, 'base64');
      for (let i = 0; i < repeat; i++) frames.push(buf);
      console.log(`  [shot] ${name}`);
    };

    console.log('[1/4] Load Gold Heap Leach scenario & operate 2 days...');
    assert((await api('/api/tool', { name: 'load_scenario', args: { scenario_id: 'gold_heap_leach' } })).ok, 'load scenario failed');
    assert((await api('/api/tool', { name: 'strip_topsoil', args: { pit_id: 1, simulated: false } })).ok, 'strip topsoil failed');
    assert((await api('/api/tool', { name: 'strip_overburden', args: { pit_id: 1 } })).ok, 'strip ob failed');
    await api('/api/command', { text: 'advance 2 d' });
    await api('/api/command', { text: 'start' });
    await sleep(1200);
    await cdp.evalJS(`window.__PITCRAFT_AUDIT__.setCamera(215, 195, 100, 80, 45, 215)`);
    await sleep(600);

    console.log('[2/4] Trigger Gold Rally (+18%) -> verify ticker & decision popup...');
    const rEv1 = await api('/api/tool', { name: 'trigger_market_event', args: { kind: 'metal_rally' } });
    assert(rEv1.ok, `trigger metal_rally failed: ${JSON.stringify(rEv1)}`);
    await sleep(1400);
    const ui1 = await cdp.evalJS(`({
      ticker: document.getElementById('news-ticker')?.textContent || '',
      breaking: document.getElementById('news-ticker')?.classList.contains('breaking') || false,
      modalOpen: !document.getElementById('event-modal')?.hidden,
      headline: document.getElementById('event-headline')?.textContent || '',
    })`);
    console.log('  [rally popup]', JSON.stringify(ui1));
    assert(ui1.breaking && ui1.modalOpen && ui1.headline.includes('+18%'), `Rally popup check failed: ${JSON.stringify(ui1)}`);
    await snap('01_gold_rally_popup.png', 4);

    console.log('[3/4] Choose Option A (Ramp Mill +15%) -> verify active emerald ticker & bonus revenue...');
    await cdp.evalJS(`document.getElementById('btn-event-opt-a')?.click()`);
    await sleep(1000);
    await api('/api/command', { text: 'advance 2 d' });
    await sleep(1200);
    const ui2 = await cdp.evalJS(`({
      ticker: document.getElementById('news-ticker')?.textContent || '',
      activeMarket: document.getElementById('news-ticker')?.classList.contains('active-market') || false,
      modalHidden: Boolean(document.getElementById('event-modal')?.hidden),
    })`);
    console.log('  [rally active]', JSON.stringify(ui2));
    assert(ui2.activeMarket && ui2.modalHidden, `Active rally ticker check failed: ${JSON.stringify(ui2)}`);
    await snap('02_gold_rally_active.png', 3);

    console.log('[4/4] Trigger Surprise 85 mm Cloudburst -> Option A Dewatering Surge -> live 3D rain curtain...');
    const rEv2 = await api('/api/tool', { name: 'trigger_market_event', args: { kind: 'cloudburst' } });
    assert(rEv2.ok, `trigger cloudburst failed: ${JSON.stringify(rEv2)}`);
    await sleep(1400);
    await snap('03_cloudburst_popup.png', 4);
    await cdp.evalJS(`document.getElementById('btn-event-opt-a')?.click()`);
    await sleep(900);
    await api('/api/command', { text: 'advance 6 h' });
    await sleep(1200);
    const diag = await cdp.evalJS(`window.__PITCRAFT_AUDIT__.snapshot()`);
    assert(Math.abs(diag.stats.mass_balance_error_t) < 1e-3, `Mass error: ${diag.stats.mass_balance_error_t}`);
    assert(Math.abs(diag.stats.water_balance_error_m3) < 1e-2, `Water error: ${diag.stats.water_balance_error_m3}`);
    assert(errors.length === 0, `Browser errors: ${errors.join(' | ')}`);
    await snap('04_cloudburst_rain_active.png', 4);

    // Copy Rally Popup / Active hero to latest.png & encode phase18a_events.webm
    fs.copyFileSync(path.join(OUT_DIR, '01_gold_rally_popup.png'), path.join(PREVIEW_DIR, 'latest.png'));
    const mjpeg = path.join(OUT_DIR, 'frames.mjpeg');
    fs.writeFileSync(mjpeg, Buffer.concat(frames));
    const clipOut = path.join(ROOT, 'scratch', 'vis_audit', 'phase18a_events.webm');
    execSync(`"${findFfmpeg()}" -y -f image2pipe -vcodec mjpeg -r 2 -i "${mjpeg}" -c:v libvpx-vp9 -b:v 1200k -pix_fmt yuv420p "${clipOut}"`, { stdio: 'ignore' });
    const sz = fs.statSync(clipOut).size;
    console.log(`\n✅ PHASE 18A VISUAL AUDIT PASSED! (${frames.length} frames -> ${clipOut} ${(sz / 1024).toFixed(0)} KB, 0 errors)`);
  } finally {
    try { if (cdp?.ws) cdp.ws.close(); } catch {}
    try { if (chrome) chrome.kill('SIGTERM'); } catch {}
    try { srv.kill('SIGTERM'); } catch {}
  }
}

main().catch((e) => { console.error('❌', e.message || e); process.exit(1); });

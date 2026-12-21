#!/usr/bin/env node
/**
 * Phase 16 Visual Audit Clip: Optimised 3D Pit Shells (Starter + Ultimate),
 * Queue-Aware Dispatch, Kuz-Ram Fragmentation & Scope 1/2 Carbon Ledger + Engineer View.
 */
import { execFileSync, spawn } from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import path from 'node:path';
import process from 'node:process';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');
const OUT_DIR = path.join(ROOT, 'scratch', 'vis_audit');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function findBin(prefix, rels) {
  const pwDir = path.join(process.env.HOME || '', '.cache', 'ms-playwright');
  for (const d of fs.readdirSync(pwDir).filter((x) => x.startsWith(prefix)).sort().reverse()) {
    for (const rel of rels) {
      const p = path.join(pwDir, d, rel);
      if (fs.existsSync(p)) return p;
    }
  }
  throw new Error(`${prefix} binary not found`);
}
function getPort() {
  return new Promise((res) => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => res(p)); }); });
}
async function waitHttp(u) { for (let i = 0; i < 120; i++) { try { if ((await fetch(u)).ok) return; } catch {} await sleep(150); } throw new Error('timeout ' + u); }

async function main() {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const chromeBin = findBin('chromium-', ['chrome-linux64/chrome', 'chrome-linux/chrome']);
  const ffBin = findBin('ffmpeg-', ['ffmpeg-linux']);
  const port = await getPort();
  const srv = spawn(path.join(ROOT, '.venv/bin/python'), ['manage.py', 'runserver', `127.0.0.1:${port}`, '--noreload'], { cwd: ROOT, stdio: 'ignore' });
  const baseUrl = `http://127.0.0.1:${port}`;
  await waitHttp(`${baseUrl}/api/state`);
  const cPort = await getPort();
  const chrome = spawn(chromeBin, [
    '--headless=new', '--no-sandbox', '--disable-gpu-sandbox', '--use-gl=angle',
    '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist',
    `--remote-debugging-port=${cPort}`, '--window-size=1280,800', 'about:blank',
  ], { stdio: 'ignore' });
  await waitHttp(`http://127.0.0.1:${cPort}/json/list`);
  const t = (await (await fetch(`http://127.0.0.1:${cPort}/json/list`)).json())[0];
  const ws = new WebSocket(t.webSocketDebuggerUrl);
  let id = 0; const pend = new Map(); const errors = [];
  await new Promise((r) => ws.addEventListener('open', r));
  ws.addEventListener('message', (ev) => {
    const m = JSON.parse(ev.data);
    if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') errors.push(m.params.args.map((a) => a.value ?? a.description).join(' '));
    if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails?.text || 'JS exception');
    if (m.id && pend.has(m.id)) { const p = pend.get(m.id); pend.delete(m.id); m.error ? p.rej(new Error(m.error.message)) : p.res(m.result); }
  });
  const send = (method, params = {}) => new Promise((res, rej) => { const i = ++id; pend.set(i, { res, rej }); ws.send(JSON.stringify({ id: i, method, params })); });
  const evalJS = async (expr) => (await send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true })).result?.value;
  const api = (ep, body) => evalJS(`(async()=>{const c=(document.cookie.match(/csrftoken=([^;]+)/)||[])[1]||"";const r=await fetch(${JSON.stringify(ep)},{method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":c},body:${JSON.stringify(JSON.stringify(body))}});return r.json();})()`);

  try {
    await send('Page.enable'); await send('Runtime.enable');
    await send('Emulation.setDeviceMetricsOverride', { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false });
    await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'dark' }] });
    await send('Page.navigate', { url: `${baseUrl}/` });
    for (let i = 0; i < 100; i++) { if (await evalJS('typeof window.__PITCRAFT_AUDIT__?.setCamera === "function"')) break; await sleep(120); }

    await api('/api/command', { text: 'reset' });
    await api('/api/tool', { name: 'load_scenario', args: { scenario_id: 'gold_heap_leach' } });
    await api('/api/tool', { name: 'strip_topsoil', args: { pit_id: 1, simulated: false } });
    await api('/api/tool', { name: 'strip_overburden', args: { pit_id: 1 } });
    await api('/api/command', { text: 'advance 2 d' });
    await api('/api/command', { text: 'pause' });
    await send('Page.navigate', { url: `${baseUrl}/` });
    for (let i = 0; i < 100; i++) { if (await evalJS('typeof window.__PITCRAFT_AUDIT__?.setCamera === "function"')) break; await sleep(120); }
    await sleep(400);

    // Open Engineering & Sustainability section, trigger Optimal Pit & Cutoff + Queue-Aware + Engineer View
    await evalJS(`(() => {
      const sec = document.getElementById('sec-eng-depth');
      if (sec) { sec.open = true; sec.scrollIntoView({ behavior: 'instant', block: 'end' }); }
    })()`);
    await evalJS(`document.getElementById('btn-opt-pit')?.click()`);
    await sleep(700);
    await evalJS(`(() => {
      const sel = document.getElementById('sel-dispatch-mode');
      if (sel) { sel.value = 'queue_aware'; sel.dispatchEvent(new Event('change')); }
      const chk = document.getElementById('chk-eng-view');
      if (chk && !chk.checked) chk.click();
    })()`);
    await sleep(600);

    const mjpeg = path.join(OUT_DIR, 'phase16_eng_depth.tmp.mjpeg');
    const outWebm = path.join(OUT_DIR, 'phase16_eng_depth.webm');
    const outPng = path.join(OUT_DIR, 'phase16_eng_depth.png');
    const stream = fs.createWriteStream(mjpeg);
    for (let f = 0; f < 4; f++) {
      const ang = f * 0.14;
      await evalJS(`window.__PITCRAFT_AUDIT__.setCamera(205, 190, 96, ${(125 + Math.sin(ang) * 90).toFixed(1)}, ${(-20 + Math.cos(ang) * 40).toFixed(1)}, 210)`);
      await sleep(250);
      const shot = await send('Page.captureScreenshot', { format: 'jpeg', quality: 88 });
      stream.write(Buffer.from(shot.data, 'base64'));
      if (f === 1) {
        const png = await send('Page.captureScreenshot', { format: 'png' });
        fs.writeFileSync(outPng, Buffer.from(png.data, 'base64'));
      }
    }
    await new Promise((r) => stream.end(r));
    execFileSync(ffBin, ['-y', '-f', 'image2pipe', '-vcodec', 'mjpeg', '-r', '2', '-i', mjpeg, '-c:v', 'libvpx-vp9', '-b:v', '1200k', outWebm], { stdio: 'ignore' });
    fs.unlinkSync(mjpeg);
    if (errors.length) throw new Error(`Console/CSP errors: ${errors.join(' | ')}`);
    console.log('✅ PHASE16_CLIP_OK', outWebm, fs.statSync(outWebm).size);
  } finally {
    ws.close(); try { chrome.kill('SIGTERM'); } catch {} try { srv.kill('SIGTERM'); } catch {}
  }
}

main().catch((e) => { console.error(e); process.exit(1); });

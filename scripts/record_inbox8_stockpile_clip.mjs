#!/usr/bin/env node
/**
 * Visual Audit Clip for dev_inbox #8: Stockpile/Dump Material-Handling Choreography
 * Captures close-up of Ore Stockpile 3 showing:
 *   1. Haul trucks backing up & tipping at the tipping zone
 *   2. Spreading dozer (DZ3) pushing material across the stockpile lift
 *   3. Front-end wheel loader (FEL1) scooping ore toe & pouring into reclaim hopper -> Conveyor 1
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
  let id = 0; const pend = new Map();
  await new Promise((r) => ws.addEventListener('open', r));
  ws.addEventListener('message', (ev) => { const m = JSON.parse(ev.data); if (m.id && pend.has(m.id)) { const p = pend.get(m.id); pend.delete(m.id); m.error ? p.rej(new Error(m.error.message)) : p.res(m.result); } });
  const send = (method, params = {}) => new Promise((res, rej) => { const i = ++id; pend.set(i, { res, rej }); ws.send(JSON.stringify({ id: i, method, params })); });
  const evalJS = async (expr) => (await send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true })).result?.value;
  const api = (ep, body) => evalJS(`(async()=>{const c=(document.cookie.match(/csrftoken=([^;]+)/)||[])[1]||"";const r=await fetch(${JSON.stringify(ep)},{method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":c},body:${JSON.stringify(JSON.stringify(body))}});return r.json();})()`);

  try {
    await send('Page.enable'); await send('Runtime.enable');
    await send('Emulation.setDeviceMetricsOverride', { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false });
    await send('Page.navigate', { url: `${baseUrl}/` });
    for (let i = 0; i < 100; i++) { if (await evalJS('typeof window.__PITCRAFT_AUDIT__?.setCamera === "function"')) break; await sleep(120); }

    await api('/api/command', { text: 'reset' });
    await api('/api/tool', { name: 'load_scenario', args: { scenario_id: 'gold_heap_leach' } });
    await api('/api/tool', { name: 'strip_topsoil', args: { pit_id: 1, simulated: false } });
    await api('/api/tool', { name: 'strip_overburden', args: { pit_id: 1 } });
    await api('/api/command', { text: 'advance 2 d' });
    await api('/api/command', { text: 'speed 8' });
    await api('/api/command', { text: 'start' });
    await send('Page.navigate', { url: `${baseUrl}/` });
    for (let i = 0; i < 100; i++) { if (await evalJS('typeof window.__PITCRAFT_AUDIT__?.setCamera === "function"')) break; await sleep(120); }
    await sleep(500);

    // Focus close-up on Ore Stockpile 3 tipping zone, DZ3 dozer, and FEL1 reclaim hopper -> Conveyor 1
    await evalJS('window.__PITCRAFT_AUDIT__.setCamera(365, 190, 108, 285, 120, 148)');
    await sleep(400);

    const mjpeg = path.join(OUT_DIR, 'inbox8_stockpile_handling.tmp.mjpeg');
    const outWebm = path.join(OUT_DIR, 'inbox8_stockpile_handling.webm');
    const outPng = path.join(OUT_DIR, 'inbox8_stockpile_handling.png');
    const stream = fs.createWriteStream(mjpeg);
    for (let f = 0; f < 6; f++) {
      const shot = await send('Page.captureScreenshot', { format: 'jpeg', quality: 86 });
      stream.write(Buffer.from(shot.data, 'base64'));
      if (f === 2) {
        const png = await send('Page.captureScreenshot', { format: 'png' });
        fs.writeFileSync(outPng, Buffer.from(png.data, 'base64'));
      }
      await sleep(500);
    }
    await new Promise((r) => stream.end(r));
    execFileSync(ffBin, ['-y', '-f', 'image2pipe', '-vcodec', 'mjpeg', '-r', '2', '-i', mjpeg, '-c:v', 'libvpx-vp9', '-b:v', '1200k', outWebm], { stdio: 'ignore' });
    fs.unlinkSync(mjpeg);
    console.log('✅ INBOX8_CLIP_OK', outWebm, fs.statSync(outWebm).size);
  } finally {
    ws.close(); try { chrome.kill('SIGTERM'); } catch {} try { srv.kill('SIGTERM'); } catch {}
  }
}

main().catch((e) => { console.error(e); process.exit(1); });

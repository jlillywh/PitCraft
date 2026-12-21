#!/usr/bin/env node
/**
 * Phase 17 Visual Audit Clip: Friendly AI Blueprint Mentor Review + One-Tap Engineering Fix.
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

    // Set up AU-EASY-101 with deliberate beginner blueprint mistakes: dump over orebody + CIL plant without TSF
    await api('/api/tool', { name: 'set_geology_seed', args: { seed_code: 'AU-EASY-101' } });
    await api('/api/tool', { name: 'propose_dump', args: { x: 165, y: 165, width: 80, length: 70, lift_height: 10 } });
    await api('/api/tool', { name: 'confirm_build', args: {} });
    await api('/api/tool', { name: 'propose_plant', args: { x: 355, y: 280, width: 65, length: 45, route: 'cil', throughput_tpd: 6000 } });
    await api('/api/tool', { name: 'confirm_build', args: {} });
    await send('Page.navigate', { url: `${baseUrl}/` });
    for (let i = 0; i < 100; i++) { if (await evalJS('typeof window.__PITCRAFT_AUDIT__?.setCamera === "function"')) break; await sleep(120); }
    await sleep(400);

    const mjpeg = path.join(OUT_DIR, 'phase17_mentor.tmp.mjpeg');
    const outWebm = path.join(OUT_DIR, 'phase17_mentor.webm');
    const outPng = path.join(OUT_DIR, 'phase17_mentor.png');
    const stream = fs.createWriteStream(mjpeg);

    // Frame 0: Click Blueprint Review -> Friendly AI Mentor panel opens with findings
    await evalJS(`document.getElementById('btn-tutor-mentor')?.click()`);
    await sleep(700);
    const beforeScore = await evalJS(`document.getElementById('mentor-grade')?.textContent || ''`);
    const shot0 = await send('Page.captureScreenshot', { format: 'jpeg', quality: 88 });
    stream.write(Buffer.from(shot0.data, 'base64'));
    stream.write(Buffer.from(shot0.data, 'base64'));
    const png0 = await send('Page.captureScreenshot', { format: 'png' });
    fs.writeFileSync(outPng, Buffer.from(png0.data, 'base64'));

    // Frame 1: Click one-tap Storm Pond fix -> builds pond & re-scores higher!
    await evalJS(`document.querySelector('.mentor-fix-btn[data-rule="storm_hydrology"]')?.click()`);
    await sleep(900);
    const afterScore = await evalJS(`document.getElementById('mentor-grade')?.textContent || ''`);
    const shot1 = await send('Page.captureScreenshot', { format: 'jpeg', quality: 88 });
    stream.write(Buffer.from(shot1.data, 'base64'));
    stream.write(Buffer.from(shot1.data, 'base64'));

    await new Promise((r) => stream.end(r));
    execFileSync(ffBin, ['-y', '-f', 'image2pipe', '-vcodec', 'mjpeg', '-r', '1', '-i', mjpeg, '-c:v', 'libvpx-vp9', '-b:v', '1200k', outWebm], { stdio: 'ignore' });
    fs.unlinkSync(mjpeg);
    if (errors.length) throw new Error(`Console/CSP errors: ${errors.join(' | ')}`);
    console.log(`✅ PHASE17_MENTOR_OK before="${beforeScore}" after="${afterScore}" size=${fs.statSync(outWebm).size}`);
  } finally {
    ws.close(); try { chrome.kill('SIGTERM'); } catch {} try { srv.kill('SIGTERM'); } catch {}
  }
}

main().catch((e) => { console.error(e); process.exit(1); });

#!/usr/bin/env node
/**
 * PitCraft Phase 11 Preview Screenshot & Playable Demo Video Recorder
 *
 * Captures:
 *   - Fresh 1440x900 dashboard screenshot (--screenshot /home/jason/MissionControl/previews/pitcraft/latest.png)
 *   - 12-second playable VP9 WebM demo video (--video /home/jason/MissionControl/previews/pitcraft/demo.webm)
 *     showing live mine operations, Embedded AI Tutor Cause -> Effect -> Fix diagnosis,
 *     and Phase 11 Select-to-Edit mid-run mine expansions (Pit deepening, Stockpile +1 Lift, TSF +3 m Dam Raise).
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
const FPS = 2;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function parseArgs(argv) {
  const out = {
    screenshot: '/home/jason/MissionControl/previews/pitcraft/latest.png',
    video: '/home/jason/MissionControl/previews/pitcraft/demo.webm',
  };
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === '--screenshot' && argv[i + 1]) out.screenshot = path.resolve(argv[++i]);
    else if (argv[i] === '--video' && argv[i + 1]) out.video = path.resolve(argv[++i]);
  }
  return out;
}

function findChrome() {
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
  throw new Error('Chrome binary not found');
}

function findFfmpeg() {
  const home = process.env.HOME || '';
  const pwDir = path.join(home, '.cache', 'ms-playwright');
  if (fs.existsSync(pwDir)) {
    const dirs = fs.readdirSync(pwDir).filter((d) => d.startsWith('ffmpeg-')).sort().reverse();
    for (const d of dirs) {
      const p = path.join(pwDir, d, 'ffmpeg-linux');
      if (fs.existsSync(p)) return p;
    }
  }
  for (const p of ['/usr/bin/ffmpeg', '/usr/local/bin/ffmpeg']) {
    if (fs.existsSync(p)) return p;
  }
  throw new Error('ffmpeg binary not found');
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
  const py = fs.existsSync(path.join(ROOT, '.venv/bin/python')) ? path.join(ROOT, '.venv/bin/python') : 'python3';
  return spawn(py, ['manage.py', 'runserver', `127.0.0.1:${port}`, '--noreload'], {
    cwd: ROOT,
    stdio: ['ignore', 'ignore', 'pipe'],
    env: { ...process.env, PYTHONUNBUFFERED: '1' },
  });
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
  return { child, wsUrl: page.webSocketDebuggerUrl };
}

class CDP {
  constructor(wsUrl) {
    this.wsUrl = wsUrl;
    this.id = 0;
    this.pending = new Map();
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
    if (r.exceptionDetails) {
      throw new Error(`Page JS error: ${r.exceptionDetails.exception?.description || r.exceptionDetails.text}`);
    }
    return r.result ? r.result.value : undefined;
  }
  close() {
    try { this.ws?.close(); } catch {}
  }
}

function encodeMjpegToWebm(ffmpegBin, mjpegPath, outPath, fps) {
  return new Promise((resolve, reject) => {
    const proc = spawn(ffmpegBin, [
      '-hide_banner', '-loglevel', 'warning', '-y',
      '-f', 'image2pipe', '-vcodec', 'mjpeg', '-framerate', String(fps),
      '-i', mjpegPath,
      '-vf', 'scale=1280:800',
      '-c:v', 'libvpx-vp9', '-crf', '30', '-b:v', '0',
      '-deadline', 'realtime', '-cpu-used', '8', '-row-mt', '1', '-threads', '4',
      '-pix_fmt', 'yuv420p',
      outPath,
    ], { stdio: ['ignore', 'ignore', 'pipe'] });
    let stderr = '';
    proc.stderr.on('data', (d) => { stderr += d.toString(); });
    proc.on('close', (code) => (code === 0 ? resolve() : reject(new Error(`ffmpeg exited ${code}: ${stderr}`))));
    proc.on('error', reject);
  });
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  fs.mkdirSync(path.dirname(args.screenshot), { recursive: true });
  fs.mkdirSync(path.dirname(args.video), { recursive: true });

  const chromeBin = findChrome();
  const ffmpegBin = findFfmpeg();
  const port = await getFreePort();
  const server = startDjangoServer(port);
  const baseUrl = `http://127.0.0.1:${port}`;
  await waitForHttp(`${baseUrl}/api/state`, 20000);

  const chrome = await launchChrome(chromeBin);
  const cdp = new CDP(chrome.wsUrl);

  try {
    await cdp.connect();
    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');
    await cdp.send('Emulation.setDeviceMetricsOverride', {
      width: VIEW_W, height: VIEW_H, deviceScaleFactor: 1, mobile: false,
    });

    const waitFor = async (expr, desc, timeoutMs = 20000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < timeoutMs) {
        if (await cdp.evalJS(expr)) return;
        await sleep(120);
      }
      throw new Error(`Timed out waiting for: ${desc}`);
    };

    const apiPost = async (ep, payload) => cdp.evalJS(`(async () => {
      const csrf = (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || '';
      const r = await fetch(${JSON.stringify(ep)}, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf },
        body: ${JSON.stringify(JSON.stringify(payload))},
      });
      return r.json();
    })()`);

    console.log('[Demo] Building full living gold mine and advancing to Day 3.5...');
    await cdp.send('Page.navigate', { url: `${baseUrl}/` });
    await waitFor(`typeof window.__PITCRAFT_AUDIT__?.setCamera === 'function'`, 'PitCraft ready');
    await sleep(300);

    await apiPost('/api/command', { text: 'reset' });
    const build = async (name, a) => {
      const r1 = await apiPost('/api/tool', { name, args: a });
      if (!r1.ok) throw new Error(`${name} failed: ${JSON.stringify(r1)}`);
      const r2 = await apiPost('/api/tool', { name: 'confirm_build', args: {} });
      if (!r2.ok) throw new Error(`confirm_build after ${name} failed: ${JSON.stringify(r2)}`);
    };

    await apiPost('/api/tool', { name: 'drill_grid', args: { x: 155, y: 150, width: 80, length: 80, spacing_m: 40, depth_m: 50 } });
    await build('propose_pit', { x: 155, y: 150, width: 90, length: 80, depth: 25, batter_angle_deg: 70, berm_width_m: 4 });
    await build('propose_topsoil_stockpile', { x: 50, y: 155, width: 70, length: 60, lift_height: 5 });
    await build('propose_dump', { x: 330, y: 260, width: 100, length: 90, lift_height: 10 });
    await build('propose_stockpile', { x: 330, y: 140, width: 85, length: 85, lift_height: 10 });
    await build('propose_paf_dump', { x: 330, y: 30, width: 80, length: 75, lift_height: 10 });
    await build('propose_plant', { x: 200, y: 290, width: 70, length: 45, route: 'cil', throughput_tpd: 4000, recovery: 0.92 });
    await build('propose_tsf', { x: 45, y: 265, width: 115, length: 95, dam_height_m: 15 });
    await build('propose_haul_road', { points: [[150, 185], [125, 185]] });
    await build('propose_haul_road', { points: [[250, 190], [295, 190], [295, 305], [325, 305]] });
    await build('propose_haul_road', { points: [[295, 190], [325, 180]] });
    await build('propose_haul_road', { points: [[295, 190], [295, 70], [325, 70]] });
    await build('propose_conveyor', { stockpile_id: 3, plant_id: 1, points: [[330, 210], [270, 305]] });
    await build('propose_pipeline', { plant_id: 1, tsf_id: 1, points: [[200, 312], [160, 312]] });
    await build('propose_water_pond', { x: 215, y: 40, width: 55, length: 48, kind: 'contact_pond', depth_m: 4.5 });
    await build('propose_water_pipe', { points: [[200, 150], [200, 118], [238, 88]] });
    await build('propose_pump', { x: 200, y: 146, capacity_m3_day: 3500 });
    await apiPost('/api/tool', { name: 'assign_excavator', args: { pit_id: 1, dump_id: 2, stockpile_id: 3, paf_dump_id: 4 } });
    await apiPost('/api/tool', { name: 'buy_equipment', args: { kind: 'excavator', count: 1 } });
    await apiPost('/api/tool', { name: 'buy_equipment', args: { kind: 'truck', count: 3 } });
    await apiPost('/api/command', { text: 'autoblast on' });
    await apiPost('/api/tool', { name: 'strip_topsoil', args: { pit_id: 1, simulated: false } });
    await apiPost('/api/tool', { name: 'strip_overburden', args: { pit_id: 1 } });
    await apiPost('/api/command', { text: 'advance 3.5 d' });
    await apiPost('/api/command', { text: 'speed 20' });
    await apiPost('/api/command', { text: 'start' });

    await cdp.send('Page.navigate', { url: `${baseUrl}/` });
    await waitFor(`window.__PITCRAFT_AUDIT__?.snapshot()?.excavators?.length >= 2`, 'Mine scene loaded');
    await cdp.evalJS(`window.__PITCRAFT_AUDIT__.setCamera(225, 195, 100, 145, -40, 245)`);
    await sleep(600);

    // 1. Capture crisp 1440x900 dashboard preview screenshot
    console.log(`[Demo] Saving dashboard screenshot -> ${args.screenshot}`);
    const pngShot = await cdp.send('Page.captureScreenshot', { format: 'png' });
    fs.writeFileSync(args.screenshot, Buffer.from(pngShot.data, 'base64'));

    // 2. Record 12-second playable demo video (24 frames @ 2 fps)
    const mjpegPath = `${args.video}.tmp.mjpeg`;
    const mjpegStream = fs.createWriteStream(mjpegPath);
    const totalFrames = 24;
    console.log(`[Demo] Recording 12s playable Phase 11 demo video (${totalFrames} frames @ ${FPS} fps)...`);

    for (let f = 0; f < totalFrames; f++) {
      // Scripted Phase 11 + 11b interactive showcase beats:
      if (f === 4) {
        // Beat 1: Click embedded AI Tutor chip "Why throttled?"
        await cdp.evalJS(`document.querySelector('.tutor-chip[data-tutor="bottlenecks"]')?.click()`);
        await sleep(500);
      } else if (f === 9) {
        // Beat 2: Focus Pit 1 + pin Inspector -> shows 3D upstream/downstream network glow + live delta previews!
        await apiPost('/api/tool', { name: 'control_camera', args: { target: 'pit:1', zoom: 'medium', inspect: true } });
        await sleep(650);
      } else if (f === 14) {
        // Beat 3: Trigger Phase 2 Lateral Pit Pushback (North +20 m) via the live Inspector button!
        await cdp.evalJS(`(() => {
          const dir = document.getElementById('ed-pb-dir');
          const wid = document.getElementById('ed-pb-m');
          if (dir) dir.value = 'north';
          if (wid) wid.value = '20';
          document.getElementById('btn-ed-pit-pushback')?.click();
        })()`);
        await sleep(550);
      } else if (f === 18) {
        // Beat 4: Lateral Ore Stockpile Footprint Extension (East +20 m) + Staged TSF +3 m Raise & pull back to overview
        await apiPost('/api/tool', { name: 'expand_dump_footprint', args: { dump_id: 3, direction: 'east', expand_m: 20 } });
        await apiPost('/api/tool', { name: 'raise_tsf_dam', args: { tsf_id: 1, raise_m: 3.0, staged: true } });
        await cdp.evalJS(`window.__PITCRAFT_AUDIT__.setCamera(225, 195, 100, 155, -35, 250)`);
        await sleep(450);
      }

      const shot = await cdp.send('Page.captureScreenshot', { format: 'jpeg', quality: 86 });
      mjpegStream.write(Buffer.from(shot.data, 'base64'));
      if ((f + 1) % 6 === 0) console.log(`   [Demo] captured ${f + 1}/${totalFrames} frames`);
      await sleep(250);
    }

    await new Promise((res) => mjpegStream.end(res));
    await encodeMjpegToWebm(ffmpegBin, mjpegPath, args.video, FPS);
    try { fs.unlinkSync(mjpegPath); } catch {}
    console.log(`✅ Saved preview screenshot (${args.screenshot}) and demo video (${args.video})`);
  } finally {
    cdp.close();
    try { chrome.child.kill('SIGTERM'); } catch {}
    try { server.kill('SIGTERM'); } catch {}
  }
}

main().catch((err) => {
  console.error('❌ DEMO RECORDER FAILED:\n', err.stack || err.message);
  process.exit(1);
});

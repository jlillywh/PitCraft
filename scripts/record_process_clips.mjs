#!/usr/bin/env node
/**
 * PitCraft Process Visualization Watcher — Headless Chromium Video & Filmstrip Recorder
 *
 * Records 6 targeted close-up 10-12s WebM video clips + labeled 3x2 keyframe filmstrips
 * under scratch/vis_audit/ (or --out <dir>) covering every core mining engineering process:
 *   [1] Pre-Strip & Topsoil (dozer lanes, windrow, wheel loader, topsoil pad layering)
 *   [2] Pit Excavation & Bench/Ramp Loading (excavators, wall ramp, truck spotting/loading, drill rig)
 *   [3] Haulage & Multi-Bay 37-deg Dumping (haul road traffic, water truck, crest tipping, spreading dozer)
 *   [4] ROM Reclaim, Processing Plant & TSF Tailings (ROM hopper/loader, conveyor, CIL mill, slurry pipe, TSF beach/pond)
 *   [5] Water Management & Dewatering (pit sump lake, pump stations, water pipes, ponds, drainage channels)
 *   [6] Full-Mine Overview & Material/Water/Cost HUD Readability
 *
 * Zero external npm dependencies: uses Chromium CDP + Playwright's bundled ffmpeg-linux (VP9 WebM).
 *
 * Usage:
 *   node scripts/record_process_clips.mjs [--out scratch/vis_audit] [--url http://127.0.0.1:8001] [--only 1,2,3]
 */

import { spawn } from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import path from 'node:path';
import process from 'node:process';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');
const VIEW_W = 1280;
const VIEW_H = 720;
const FPS = 2;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function parseArgs(argv) {
  const out = { url: null, outDir: path.join(ROOT, 'scratch', 'vis_audit'), only: null };
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === '--url' && argv[i + 1]) out.url = argv[++i];
    else if ((argv[i] === '--out' || argv[i] === '--out-dir') && argv[i + 1]) out.outDir = path.resolve(argv[++i]);
    else if (argv[i] === '--only' && argv[i + 1]) {
      out.only = new Set(argv[++i].split(',').map((s) => Number(s.trim())).filter(Boolean));
    }
  }
  return out;
}

function assert(cond, msg) {
  if (!cond) throw new Error(`RECORDER ERROR: ${msg}`);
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

function findFfmpeg() {
  const envBin = process.env.FFMPEG_BIN;
  if (envBin && fs.existsSync(envBin)) return envBin;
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
  throw new Error('Could not find ffmpeg binary (Playwright ffmpeg-linux or system ffmpeg).');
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

function encodeMjpegToWebm(ffmpegBin, mjpegPath, outPath, fps) {
  return new Promise((resolve, reject) => {
    const proc = spawn(ffmpegBin, [
      '-hide_banner',
      '-loglevel', 'warning',
      '-y',
      '-f', 'image2pipe',
      '-vcodec', 'mjpeg',
      '-framerate', String(fps),
      '-i', mjpegPath,
      '-c:v', 'libvpx-vp9',
      '-crf', '32',
      '-b:v', '0',
      '-deadline', 'realtime',
      '-cpu-used', '8',
      '-row-mt', '1',
      '-threads', '4',
      '-pix_fmt', 'yuv420p',
      outPath,
    ], { stdio: ['ignore', 'ignore', 'pipe'] });
    let stderr = '';
    proc.stderr.on('data', (d) => { stderr += d.toString(); });
    proc.on('close', (code) => {
      if (code === 0) resolve();
      else reject(new Error(`ffmpeg exited ${code}: ${stderr}`));
    });
    proc.on('error', reject);
  });
}

async function buildFilmstripPng(cdp, title, keyframes, outPath) {
  // keyframes: [{ b64, caption }] (6 frames -> 3 cols x 2 rows)
  const dataUrl = await cdp.evalJS(`(async () => {
    const frames = ${JSON.stringify(keyframes)};
    const cols = 3, rows = 2;
    const tileW = 600, tileH = 375;
    const headerH = 44, captionH = 26, pad = 8;
    const W = cols * tileW + (cols + 1) * pad;
    const H = headerH + rows * (tileH + captionH) + (rows + 1) * pad;
    const c = document.createElement('canvas');
    c.width = W; c.height = H;
    const ctx = c.getContext('2d');
    ctx.fillStyle = '#0f141b';
    ctx.fillRect(0, 0, W, H);
    ctx.fillStyle = '#e8eef5';
    ctx.font = 'bold 20px sans-serif';
    ctx.fillText(${JSON.stringify(title)}, pad + 6, 29);

    for (let i = 0; i < frames.length; i++) {
      const col = i % cols;
      const row = Math.floor(i / cols);
      const x = pad + col * (tileW + pad);
      const y = headerH + pad + row * (tileH + captionH + pad);
      const img = new Image();
      img.src = 'data:image/jpeg;base64,' + frames[i].b64;
      await new Promise((res, rej) => { img.onload = res; img.onerror = rej; });
      ctx.drawImage(img, x, y, tileW, tileH);
      ctx.strokeStyle = '#334155';
      ctx.lineWidth = 1.5;
      ctx.strokeRect(x, y, tileW, tileH);
      ctx.fillStyle = '#16202c';
      ctx.fillRect(x, y + tileH, tileW, captionH);
      ctx.fillStyle = '#cbd5e1';
      ctx.font = '13px monospace';
      ctx.fillText(frames[i].caption, x + 8, y + tileH + 17);
    }
    return c.toDataURL('image/png').split(',')[1];
  })()`);
  fs.writeFileSync(outPath, Buffer.from(dataUrl, 'base64'));
}

async function main() {
  const args = parseArgs(process.argv.slice(2));
  fs.mkdirSync(args.outDir, { recursive: true });
  const wantClip = (n) => !args.only || args.only.has(n);

  const chromeBin = findChrome();
  const ffmpegBin = findFfmpeg();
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
  const summary = { recorded_at: new Date().toISOString(), fps: FPS, clips: {} };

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

    const apiGet = async (ep) => cdp.evalJS(`(async () => (await fetch(${JSON.stringify(ep)})).json())()`);

    const setCamera = async (tx, ty, tz, cx, cy, cz) => {
      await cdp.evalJS(`window.__PITCRAFT_AUDIT__.setCamera(${tx}, ${ty}, ${tz}, ${cx}, ${cy}, ${cz})`);
    };

    const setPanelsCollapsed = async (statsCollapsed, consoleCollapsed) => {
      await cdp.evalJS(`(() => {
        const s = document.getElementById('stats');
        const c = document.getElementById('console');
        if (s) s.classList.toggle('collapsed', ${Boolean(statsCollapsed)});
        if (c) c.classList.toggle('collapsed', ${Boolean(consoleCollapsed)});
      })()`);
      await sleep(120);
    };

    const recordClip = async ({ id, slug, title, durationSec, cameraFn, afterFrame }) => {
      const totalFrames = Math.round(durationSec * FPS);
      const frameIntervalMs = Math.round(1000 / FPS);
      const keyIndices = new Set();
      for (let k = 0; k < 6; k++) {
        keyIndices.add(Math.round((k * (totalFrames - 1)) / 5));
      }

      const webmPath = path.join(args.outDir, `${slug}.webm`);
      const stripPath = path.join(args.outDir, `${slug}_filmstrip.png`);
      const mjpegPath = path.join(args.outDir, `${slug}.tmp.mjpeg`);
      const mjpegStream = fs.createWriteStream(mjpegPath);
      const keyframes = [];

      const startState = await apiGet('/api/state');
      const startAudit = await cdp.evalJS(`window.__PITCRAFT_AUDIT__.snapshot()`);
      let minClearance = 999;
      let maxOverhang = 0;
      let dumpOverlapCount = 0;

      console.log(`[Clip ${id}] Recording ${slug}.webm (${totalFrames} frames @ ${FPS} fps = ${durationSec}s)...`);
      for (let f = 0; f < totalFrames; f++) {
        const t0 = Date.now();
        const frac = totalFrames > 1 ? f / (totalFrames - 1) : 0;
        if (cameraFn) await cameraFn(frac, f);
        if (afterFrame) await afterFrame(frac, f);

        const shot = await cdp.send('Page.captureScreenshot', { format: 'jpeg', quality: 84 });
        const buf = Buffer.from(shot.data, 'base64');
        mjpegStream.write(buf);

        const snap = await cdp.evalJS(`window.__PITCRAFT_AUDIT__.snapshot()`);
        for (const eq of [...(snap.excavators || []), ...(snap.trucks || []), ...(snap.topsoilCrew || [])]) {
          if (typeof eq.clearanceM === 'number') minClearance = Math.min(minClearance, eq.clearanceM);
        }
        for (const r of (snap.dumpRamps || [])) {
          if (typeof r.overhangM === 'number') maxOverhang = Math.max(maxOverhang, r.overhangM);
        }
        const dumpers = (snap.trucks || []).filter((t) => t.state === 'dump');
        for (let i = 0; i < dumpers.length; i++) {
          for (let j = i + 1; j < dumpers.length; j++) {
            const d = Math.hypot(dumpers[i].wx - dumpers[j].wx, dumpers[i].wy - dumpers[j].wy);
            if (d < 4.0) dumpOverlapCount++;
          }
        }

        if (keyIndices.has(f)) {
          const clk = await cdp.evalJS(`document.getElementById('clock')?.textContent?.trim() || ''`);
          const dug = Math.round(snap.stats?.tonnes_dug || 0).toLocaleString();
          keyframes.push({
            b64: shot.data,
            caption: `t=${(f / FPS).toFixed(1)}s | ${clk} | dug ${dug} t | EX:${snap.excavators.length} TR:${snap.trucks.length}`,
          });
        }
        if ((f + 1) % 10 === 0 || f === totalFrames - 1) console.log(`   [Clip ${id}] captured ${f + 1}/${totalFrames} frames`);
        const elapsed = Date.now() - t0;
        if (elapsed < frameIntervalMs) await sleep(frameIntervalMs - elapsed);
      }

      await new Promise((res) => mjpegStream.end(res));
      await encodeMjpegToWebm(ffmpegBin, mjpegPath, webmPath, FPS);
      try { fs.unlinkSync(mjpegPath); } catch {}
      await buildFilmstripPng(cdp, title, keyframes, stripPath);
      const endState = await apiGet('/api/state');
      const endAudit = await cdp.evalJS(`window.__PITCRAFT_AUDIT__.snapshot()`);

      const st0 = startState.stats || {};
      const st1 = endState.stats || {};
      summary.clips[slug] = {
        id,
        title,
        webm: path.relative(ROOT, webmPath),
        filmstrip: path.relative(ROOT, stripPath),
        duration_s: durationSec,
        frames: totalFrames,
        sim_time_start_s: Math.round(startAudit.simTime || 0),
        sim_time_end_s: Math.round(endAudit.simTime || 0),
        tonnes_dug_delta: Math.round((st1.tonnes_dug || 0) - (st0.tonnes_dug || 0)),
        ore_dug_t: Math.round(st1.ore_dumped_t || 0),
        waste_dug_t: Math.round(st1.waste_dumped_t || 0),
        ore_milled_t: Math.round(st1.ore_processed_t || 0),
        gold_poured_oz: Number((st1.gold_recovered_oz || 0).toFixed(2)),
        pit_water_m3: Math.round(st1.pit_water_m3 || 0),
        pit_water_depth_m: Number((st1.pit_water_depth_m || 0).toFixed(2)),
        water_ponds_m3: Math.round(st1.water_ponds_m3 || 0),
        tsf_pond_m3: Math.round(st1.tsf_pond_m3 || 0),
        tsf_freeboard_m: Number((st1.tsf_freeboard_m ?? 0).toFixed(2)),
        cash_balance_usd: Math.round(st1.cash_balance_usd || 0),
        mass_balance_error_t: Number((st1.mass_balance_error_t || 0).toFixed(6)),
        water_balance_error_m3: Number((st1.water_balance_error_m3 || 0).toFixed(6)),
        min_clearance_m: minClearance < 900 ? Number(minClearance.toFixed(2)) : null,
        max_dump_overhang_m: Number(maxOverhang.toFixed(2)),
        dump_overlap_frames: dumpOverlapCount,
        feedback_alerts: endState.feedback?.alerts || [],
      };
      console.log(`   -> saved ${slug}.webm & ${slug}_filmstrip.png (minClearance=${summary.clips[slug].min_clearance_m}m, dugDelta=${summary.clips[slug].tonnes_dug_delta}t)`);
    };

    // -------------------------------------------------------- Load & Build Complete Gold Mine
    console.log('[Setup] Loading PitCraft and building complete educational gold mine with water conveyance...');
    await cdp.send('Page.navigate', { url: `${baseUrl}/` });
    await waitFor(`typeof window.__PITCRAFT_AUDIT__?.setCamera === 'function'`, 'Three.js + audit hook ready');
    await sleep(300);

    await apiPost('/api/command', { text: 'reset' });
    const build = async (name, a) => {
      const r1 = await apiPost('/api/tool', { name, args: a });
      assert(r1.ok, `Tool ${name} failed: ${JSON.stringify(r1)}`);
      const r2 = await apiPost('/api/tool', { name: 'confirm_build', args: {} });
      assert(r2.ok, `confirm_build after ${name} failed: ${JSON.stringify(r2)}`);
    };

    // 1. Exploration grid over Main Gold Zone
    await apiPost('/api/tool', { name: 'drill_grid', args: { x: 155, y: 150, width: 80, length: 80, spacing_m: 40, depth_m: 50 } });
    // 2. Pit, Topsoil Pile, Waste Dump, Ore Stockpile, PAF Dump, CIL Plant, TSF
    await build('propose_pit', { x: 155, y: 150, width: 90, length: 80, depth: 30, batter_angle_deg: 70, berm_width_m: 4 });
    await build('propose_topsoil_stockpile', { x: 50, y: 155, width: 70, length: 60, lift_height: 5 });
    await build('propose_dump', { x: 330, y: 260, width: 100, length: 90, lift_height: 10 });
    await build('propose_stockpile', { x: 330, y: 140, width: 80, length: 80, lift_height: 10 });
    await build('propose_paf_dump', { x: 330, y: 30, width: 80, length: 75, lift_height: 10 });
    await build('propose_plant', { x: 200, y: 290, width: 70, length: 45, route: 'cil', throughput_tpd: 4000, recovery: 0.92 });
    await build('propose_tsf', { x: 45, y: 265, width: 115, length: 95, dam_height_m: 15 });
    // 3. Haul roads (West topsoil road + East main haulage spine)
    await build('propose_haul_road', { points: [[150, 185], [125, 185]] });
    await build('propose_haul_road', { points: [[250, 190], [295, 190], [295, 305], [325, 305]] });
    await build('propose_haul_road', { points: [[295, 190], [325, 180]] });
    await build('propose_haul_road', { points: [[295, 190], [295, 70], [325, 70]] });
    // 4. Ore Conveyor & Slurry/Reclaim Pipeline
    await build('propose_conveyor', { stockpile_id: 3, plant_id: 1, points: [[330, 210], [270, 305]] });
    await build('propose_pipeline', { plant_id: 1, tsf_id: 1, points: [[200, 312], [160, 312]] });
    // 5. Full Water Management Infrastructure (Contact Pond, Sediment Pond, Channels, Water Pipes, Pump Stations)
    await build('propose_water_pond', { x: 215, y: 40, width: 55, length: 48, kind: 'contact_pond', depth_m: 4.5 });
    await build('propose_water_pond', { x: 125, y: 40, width: 55, length: 48, kind: 'sediment_pond', depth_m: 3.5 });
    await build('propose_channel', { kind: 'drainage', points: [[330, 52], [272, 62]] });
    await build('propose_channel', { kind: 'diversion', points: [[40, 120], [115, 120], [115, 35]] });
    await build('propose_water_pipe', { points: [[200, 150], [200, 118], [238, 88]] });
    await build('propose_water_pipe', { points: [[215, 64], [180, 64]] });
    await build('propose_water_pipe', { points: [[125, 88], [32, 130], [32, 265]] });
    await build('propose_pump', { x: 200, y: 146, capacity_m3_day: 3500 });
    await build('propose_pump', { x: 212, y: 66, capacity_m3_day: 3000 });
    // 6. Fleet & Assignment
    await apiPost('/api/tool', { name: 'assign_excavator', args: { pit_id: 1, dump_id: 2, stockpile_id: 3, paf_dump_id: 4 } });
    await apiPost('/api/tool', { name: 'buy_equipment', args: { kind: 'excavator', count: 1 } });
    await apiPost('/api/tool', { name: 'buy_equipment', args: { kind: 'truck', count: 3 } });
    await apiPost('/api/command', { text: 'autoblast on' });
    await apiPost('/api/command', { text: 'speed 1' });

    // Reload browser cleanly so all meshes & labels initialize fresh
    await cdp.send('Page.navigate', { url: `${baseUrl}/` });
    await waitFor(`window.__PITCRAFT_AUDIT__?.snapshot()?.excavators?.length >= 2`, 'Full mine rendered');
    await sleep(400);

    // -------------------------------------------------------- CLIP 1: Pre-Strip & Topsoil
    const rStrip = await apiPost('/api/tool', { name: 'strip_topsoil', args: { pit_id: 1, simulated: true } });
    assert(rStrip.ok, `strip_topsoil failed: ${JSON.stringify(rStrip)}`);
    await apiPost('/api/command', { text: 'advance 3 min' });
    await apiPost('/api/command', { text: 'speed 8' });
    await apiPost('/api/command', { text: 'start' });
    await waitFor(`(window.__PITCRAFT_AUDIT__?.snapshot()?.topsoilCrew?.length || 0) >= 5`, 'Topsoil crew active');

    if (wantClip(1)) {
      await setPanelsCollapsed(true, true);
      await recordClip({
        id: 1,
        slug: '01_prestrip_topsoil',
        title: '[1] Pre-Strip & Topsoil — Dozer Lanes, Windrow, Wheel Loader & Topsoil Pad',
        durationSec: 10,
        cameraFn: async (frac) => {
          // Smooth gentle pan from Pit dozer lanes/windrow toward Topsoil Pile
          const tx = 152 - frac * 34;
          const ty = 186;
          const cx = 115 - frac * 26;
          const cy = 112;
          await setCamera(tx, ty, 100, cx, cy, 154);
        },
      });
    }

    // Complete topsoil stripping & release Bench 1 Free-Dig OB, then advance to Day 3.5 deep pit
    await apiPost('/api/command', { text: 'pause' });
    await apiPost('/api/command', { text: 'advance 8 h' });
    await apiPost('/api/tool', { name: 'strip_overburden', args: { pit_id: 1 } });
    await apiPost('/api/command', { text: 'advance 3.5 d' });
    await sleep(500);

    // -------------------------------------------------------- CLIP 2: Pit Excavation & Bench/Ramp Loading
    if (wantClip(2)) {
      await setPanelsCollapsed(true, true);
      await apiPost('/api/command', { text: 'speed 12' });
      await apiPost('/api/command', { text: 'start' });
      await sleep(300);
      await recordClip({
        id: 2,
        slug: '02_pit_excavation_ramp',
        title: '[2] Pit Excavation & Bench/Ramp Loading — Excavators, Wall Ramp & Blast Safety',
        durationSec: 11,
        cameraFn: async (frac) => {
          // Close-up into pit looking across wall ramp & excavators EX1/EX2
          const ang = -0.65 + frac * 0.45;
          const dist = 82;
          const tx = 202, ty = 190, tz = 88;
          const cx = tx + Math.sin(ang) * dist;
          const cy = ty - Math.cos(ang) * dist;
          await setCamera(tx, ty, tz, cx, cy, 146);
        },
      });
      await apiPost('/api/command', { text: 'pause' });
    }

    // -------------------------------------------------------- CLIP 3: Haulage & Multi-Bay 37-deg Dumping
    if (wantClip(3)) {
      await setPanelsCollapsed(true, true);
      await apiPost('/api/command', { text: 'speed 18' });
      await apiPost('/api/command', { text: 'start' });
      await sleep(300);
      await recordClip({
        id: 3,
        slug: '03_haulage_dumping_37deg',
        title: '[3] Haulage & Multi-Bay 37-deg Dumping — Traffic, Crest Tipping & Spreading Dozer',
        durationSec: 11,
        cameraFn: async (frac) => {
          // Pan along East haul road spine to Waste Dump & Ore Stockpile 37-deg lifts
          const tx = 342 + frac * 18;
          const ty = 215 + frac * 55;
          const cx = 258 + frac * 16;
          const cy = 148 + frac * 45;
          await setCamera(tx, ty, 104, cx, cy, 162);
        },
      });
      await apiPost('/api/command', { text: 'pause' });
    }

    // Advance another 1.5 days so plenty of ore has been mined, milled, and slurried into TSF
    await apiPost('/api/command', { text: 'advance 1.5 d' });
    await sleep(400);

    // -------------------------------------------------------- CLIP 4: ROM Reclaim, Processing Plant & TSF Tailings
    if (wantClip(4)) {
      await setPanelsCollapsed(true, true);
      await apiPost('/api/command', { text: 'speed 30' });
      await apiPost('/api/command', { text: 'start' });
      await sleep(300);
      await recordClip({
        id: 4,
        slug: '04_rom_plant_tsf',
        title: '[4] ROM Reclaim, Processing Plant & TSF Tailings — Hopper, Conveyor, CIL Mill & TSF',
        durationSec: 12,
        cameraFn: async (frac) => {
          // Smooth dolly from ROM Stockpile & Hopper -> Conveyor & CIL Plant -> Slurry Pipe & TSF Beach/Pond
          const tx = 315 - frac * 185;
          const ty = 225 + frac * 88;
          const cx = 310 - frac * 180;
          const cy = 135 + frac * 78;
          await setCamera(tx, ty, 103, cx, cy, 166);
        },
      });
      await apiPost('/api/command', { text: 'pause' });
    }

    // -------------------------------------------------------- CLIP 5: Water Management & Dewatering
    if (wantClip(5)) {
      await setPanelsCollapsed(true, true);
      // Create a visible storm + pit sump lake + filled ponds, then engage dewatering pumps so drawdown & flow pulses are visible
      await apiPost('/api/tool', { name: 'set_climate', args: { rainfall_mm_day: 45, evaporation_mm_day: 2.0, zero_discharge: true } });
      await apiPost('/api/tool', { name: 'set_dewatering', args: { on: false } });
      await apiPost('/api/command', { text: 'advance 30 h' });
      await apiPost('/api/tool', { name: 'set_dewatering', args: { on: true } });
      await apiPost('/api/command', { text: 'speed 40' });
      await apiPost('/api/command', { text: 'start' });
      await sleep(400);

      await recordClip({
        id: 5,
        slug: '05_water_dewatering',
        title: '[5] Water Management & Dewatering — Pit Sump, Pumps, Water Pipes, Ponds & Channels',
        durationSec: 10,
        cameraFn: async (frac) => {
          // Frame Pit South Sump -> Dewatering Pump & Pipe -> Contact Pond & Sediment Pond -> Drainage/Diversion Channels
          const tx = 200 - frac * 18;
          const ty = 122 - frac * 22;
          const cx = 190 - frac * 20;
          const cy = -12;
          await setCamera(tx, ty, 98, cx, cy, 178);
        },
      });
      await apiPost('/api/command', { text: 'pause' });
      await apiPost('/api/tool', { name: 'set_climate', args: { rainfall_mm_day: 2.5, evaporation_mm_day: 4.5, zero_discharge: true } });
    }

    // -------------------------------------------------------- CLIP 6: Full-Mine Overview & Material/Water/Cost HUD Readability
    if (wantClip(6)) {
      await cdp.send('Emulation.setDeviceMetricsOverride', {
        width: 1440, height: 900, deviceScaleFactor: 1, mobile: false,
      });
      // Restore full HUD (Dashboard expanded + Console visible) to audit real user readability
      await setPanelsCollapsed(false, false);
      await apiPost('/api/command', { text: 'speed 20' });
      await apiPost('/api/command', { text: 'start' });
      await sleep(400);

      await recordClip({
        id: 6,
        slug: '06_overview_hud_readability',
        title: '[6] Full-Mine Overview & Material / Water / Cost HUD Readability',
        durationSec: 10,
        cameraFn: async (frac) => {
          // High isometric overview with gentle orbit, plus scroll Dashboard halfway through so Material/Water/Cost cards are all inspected
          const cx = 130 + frac * 70;
          const cy = -75 + frac * 15;
          await setCamera(225, 195, 100, cx, cy, 295);
        },
        afterFrame: async (frac) => {
          // Scroll right dashboard gradually from top (3-Pillar Flow + Cashflow) -> middle (Production/Geology) -> bottom (Plant/Water)
          await cdp.evalJS(`(() => {
            const sb = document.getElementById('stats');
            if (sb && sb.scrollHeight > sb.clientHeight) {
              sb.scrollTop = Math.round(${frac} * (sb.scrollHeight - sb.clientHeight));
            }
          })()`);
        },
      });
      await apiPost('/api/command', { text: 'pause' });
    }

    summary.errors = errors;
    const summaryPath = path.join(args.outDir, 'telemetry_summary.json');
    fs.writeFileSync(summaryPath, JSON.stringify(summary, null, 2));
    console.log(`\n✅ Recorded ${Object.keys(summary.clips).length} process clips to ${path.relative(ROOT, args.outDir)}/`);
    if (errors.length) {
      console.warn(`⚠️ ${errors.length} browser console/JS errors captured:\n  ${errors.join('\n  ')}`);
    }
  } finally {
    cdp.close();
    try { chrome.child.kill('SIGTERM'); } catch {}
    if (server) {
      try { server.kill('SIGTERM'); } catch {}
    }
  }
}

main().catch((err) => {
  console.error('\n❌ PROCESS RECORDER FAILED:\n', err.stack || err.message);
  process.exit(1);
});

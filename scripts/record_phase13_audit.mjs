#!/usr/bin/env node
/**
 * Phase 13A & 13B Visual & Simulation Realism Audit Recorder
 *
 * Captures high-resolution screenshots + smooth VP9 WebM gameplay/process clips +
 * quantitative 3D physics/geometry telemetry under scratch/vis_audit/phase13/.
 *
 * Options:
 *   --out <dir>     Output directory (default: scratch/vis_audit/phase13)
 *   --shots-only    Capture all high-res screenshots + telemetry only (fast)
 *   --demo <path>   Also save a combined highlight WebM demo video to <path>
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
const VIEW_H = 800;
const FPS = 2.5;
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function parseArgs(argv) {
  const out = {
    outDir: path.join(ROOT, 'scratch', 'vis_audit', 'phase13'),
    shotsOnly: false,
    skipP1: false,
    demoPath: '',
  };
  for (let i = 0; i < argv.length; i++) {
    if (argv[i] === '--out' && argv[i + 1]) out.outDir = path.resolve(argv[++i]);
    else if (argv[i] === '--shots-only') out.shotsOnly = true;
    else if (argv[i] === '--skip-p1') out.skipP1 = true;
    else if (argv[i] === '--demo' && argv[i + 1]) out.demoPath = path.resolve(argv[++i]);
  }
  return out;
}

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
  throw new Error('Chrome binary not found');
}

function findFfmpeg() {
  const pwDir = path.join(process.env.HOME || '', '.cache', 'ms-playwright');
  if (fs.existsSync(pwDir)) {
    for (const d of fs.readdirSync(pwDir).filter((x) => x.startsWith('ffmpeg-')).sort().reverse()) {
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
  constructor(wsUrl) { this.wsUrl = wsUrl; this.id = 0; this.pending = new Map(); this.consoleErrors = []; }
  async connect() {
    this.ws = new WebSocket(this.wsUrl);
    await new Promise((res, rej) => {
      this.ws.addEventListener('open', res, { once: true });
      this.ws.addEventListener('error', rej, { once: true });
    });
    this.ws.addEventListener('message', (ev) => {
      const m = JSON.parse(ev.data);
      if (m.method === 'Runtime.exceptionThrown') {
        this.consoleErrors.push(m.params?.exceptionDetails?.text || 'Runtime exception');
      } else if (m.method === 'Runtime.consoleAPICalled' && m.params?.type === 'error') {
        this.consoleErrors.push((m.params.args || []).map((a) => a.value || a.description || '').join(' '));
      }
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

function encodeMjpegToWebm(ffmpegBin, mjpegPath, outPath, fps) {
  return new Promise((resolve, reject) => {
    const proc = spawn(ffmpegBin, [
      '-hide_banner', '-loglevel', 'warning', '-y',
      '-f', 'image2pipe', '-vcodec', 'mjpeg', '-framerate', String(fps),
      '-i', mjpegPath,
      '-vf', 'scale=1280:800',
      '-c:v', 'libvpx-vp9', '-crf', '28', '-b:v', '0',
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
  fs.mkdirSync(args.outDir, { recursive: true });
  const chromeBin = findChrome();
  const ffmpegBin = findFfmpeg();

  const port = await getFreePort();
  const py = fs.existsSync(path.join(ROOT, '.venv/bin/python')) ? path.join(ROOT, '.venv/bin/python') : 'python3';
  const server = spawn(py, ['manage.py', 'runserver', `127.0.0.1:${port}`, '--noreload'], {
    cwd: ROOT, stdio: ['ignore', 'ignore', 'pipe'], env: { ...process.env, PYTHONUNBUFFERED: '1' },
  });
  const baseUrl = `http://127.0.0.1:${port}`;
  await waitForHttp(`${baseUrl}/api/state`, 20000);

  const cPort = await getFreePort();
  const chrome = spawn(chromeBin, [
    '--headless=new', '--no-sandbox', '--disable-gpu-sandbox', '--use-gl=angle',
    '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist',
    `--remote-debugging-port=${cPort}`, `--window-size=${VIEW_W},${VIEW_H}`, 'about:blank',
  ], { stdio: ['ignore', 'ignore', 'pipe'] });
  await waitForHttp(`http://127.0.0.1:${cPort}/json/list`, 15000);
  const targets = await (await fetch(`http://127.0.0.1:${cPort}/json/list`)).json();
  const cdp = new CDP((targets.find((t) => t.type === 'page') || targets[0]).webSocketDebuggerUrl);

  const telemetry = { shots: {}, clips: {}, consoleErrors: [] };
  const demoMjpeg = args.demoPath ? `${args.demoPath}.tmp.mjpeg` : null;
  const demoStream = demoMjpeg ? fs.createWriteStream(demoMjpeg) : null;

  try {
    await cdp.connect();
    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');
    await cdp.send('Emulation.setDeviceMetricsOverride', { width: VIEW_W, height: VIEW_H, deviceScaleFactor: 1, mobile: false });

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
        method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf },
        body: ${JSON.stringify(JSON.stringify(payload))},
      });
      return r.json();
    })()`);

    const samplePhysics = async () => cdp.evalJS(`(() => {
      const snap = window.__PITCRAFT_AUDIT__?.snapshot?.() || {};
      const trucks = (snap.trucks || []).map((t) => ({
        id: t.id, state: t.state, in_pit: !!t.in_pit,
        x: Number(t.wx ?? 0), y: Number(t.wy ?? 0),
        z: Number(t.wz ?? 0), gz: Number(t.groundZ ?? 0),
        dz: Number(t.clearanceM ?? 0),
      }));
      const excavators = (snap.excavators || []).map((e) => ({
        id: e.id, state: e.state,
        x: Number(e.wx ?? 0), y: Number(e.wy ?? 0),
        z: Number(e.wz ?? 0), gz: Number(e.groundZ ?? 0),
        dz: Number(e.clearanceM ?? 0),
      }));
      let maxTruckDz = 0, maxExcDz = 0, minTruckPair = 999;
      for (const t of trucks) maxTruckDz = Math.max(maxTruckDz, Math.abs(t.dz));
      for (const e of excavators) maxExcDz = Math.max(maxExcDz, Math.abs(e.dz));
      for (let i = 0; i < trucks.length; i++) {
        for (let j = i + 1; j < trucks.length; j++) {
          minTruckPair = Math.min(minTruckPair, Math.hypot(trucks[i].x - trucks[j].x, trucks[i].y - trucks[j].y));
        }
      }
      const toolbarOverflow = (() => {
        const tb = document.getElementById('toolbar');
        return tb ? Math.max(0, Math.round(tb.scrollWidth - tb.clientWidth)) : 0;
      })();
      const inspOverlapConsole = (() => {
        const a = document.getElementById('map-inspector');
        const b = document.getElementById('console');
        if (!a || !b || a.hidden || b.hidden) return false;
        const ra = a.getBoundingClientRect(), rb = b.getBoundingClientRect();
        return !(ra.right <= rb.left || ra.left >= rb.right || ra.bottom <= rb.top || ra.top >= rb.bottom);
      })();
      return {
        trucks, excavators,
        maxTruckDz: +maxTruckDz.toFixed(2),
        maxExcDz: +maxExcDz.toFixed(2),
        minTruckPair: minTruckPair < 900 ? +minTruckPair.toFixed(2) : null,
        toolbarOverflow,
        inspOverlapConsole,
      };
    })()`);

    const saveShot = async (name) => {
      const t0 = Date.now();
      const shot = await cdp.send('Page.captureScreenshot', { format: 'png', optimizeForSpeed: true });
      const p = path.join(args.outDir, name);
      fs.writeFileSync(p, Buffer.from(shot.data, 'base64'));
      const phys = await samplePhysics();
      telemetry.shots[name] = {
        ms: Date.now() - t0,
        maxTruckDz: phys.maxTruckDz,
        maxExcDz: phys.maxExcDz,
        minTruckPair: phys.minTruckPair,
        toolbarOverflow: phys.toolbarOverflow,
        inspOverlapConsole: phys.inspOverlapConsole,
      };
      console.log(`  [shot] ${name} (${Date.now() - t0}ms) maxTruckDz=${phys.maxTruckDz}m maxExcDz=${phys.maxExcDz}m minTruckPair=${phys.minTruckPair}m tbOver=${phys.toolbarOverflow}px inspOver=${phys.inspOverlapConsole}`);
      return p;
    };

    const recordClip = async (clipName, numFrames, onFrame) => {
      if (args.shotsOnly) {
        // Still execute key milestone callbacks so subsequent shots see the mutated state!
        for (let f = 0; f < numFrames; f++) {
          if (onFrame) await onFrame(f);
        }
        return;
      }
      const mjpegPath = path.join(args.outDir, `${clipName}.tmp.mjpeg`);
      const outPath = path.join(args.outDir, `${clipName}.webm`);
      const stream = fs.createWriteStream(mjpegPath);
      let maxTruckDz = 0, maxExcDz = 0, minPair = 999;
      console.log(`[Clip] Recording ${clipName} (${numFrames} frames @ ${FPS} fps)...`);
      for (let f = 0; f < numFrames; f++) {
        const tf0 = Date.now();
        if (onFrame) await onFrame(f);
        const shot = await cdp.send('Page.captureScreenshot', { format: 'jpeg', quality: 80, optimizeForSpeed: true });
        const buf = Buffer.from(shot.data, 'base64');
        stream.write(buf);
        if (demoStream) demoStream.write(buf);
        const phys = await samplePhysics();
        maxTruckDz = Math.max(maxTruckDz, phys.maxTruckDz);
        maxExcDz = Math.max(maxExcDz, phys.maxExcDz);
        if (phys.minTruckPair !== null) minPair = Math.min(minPair, phys.minTruckPair);
        console.log(`    f ${f + 1}/${numFrames} (${Date.now() - tf0}ms) truckDz=${phys.maxTruckDz}m excDz=${phys.maxExcDz}m minPair=${phys.minTruckPair}m`);
        await sleep(25);
      }
      await new Promise((res) => stream.end(res));
      await encodeMjpegToWebm(ffmpegBin, mjpegPath, outPath, FPS);
      try { fs.unlinkSync(mjpegPath); } catch {}
      telemetry.clips[clipName] = { frames: numFrames, maxTruckDz, maxExcDz, minTruckPair: minPair < 900 ? minPair : null };
      console.log(`  -> ${clipName}.webm done | maxTruckDz=${maxTruckDz}m maxExcDz=${maxExcDz}m minPair=${minPair < 900 ? minPair : 'n/a'}m`);
    };

    // ── Setup full Gold CIL living mine ──
    console.log('[Setup] Building full living Gold CIL mine...');
    await cdp.send('Page.navigate', { url: `${baseUrl}/` });
    await waitFor(`typeof window.__PITCRAFT_AUDIT__?.setCamera === 'function'`, 'PitCraft ready');
    await sleep(250);

    await apiPost('/api/command', { text: 'reset' });
    const build = async (name, a) => {
      const r1 = await apiPost('/api/tool', { name, args: a });
      if (!r1.ok) throw new Error(`${name} failed: ${JSON.stringify(r1)}`);
      const r2 = await apiPost('/api/tool', { name: 'confirm_build', args: {} });
      if (!r2.ok) throw new Error(`confirm ${name} failed: ${JSON.stringify(r2)}`);
    };

    await apiPost('/api/tool', { name: 'drill_grid', args: { x: 155, y: 150, width: 80, length: 80, spacing_m: 40, depth_m: 50 } });
    await build('propose_pit', { x: 155, y: 150, width: 90, length: 80, depth: 25, batter_angle_deg: 68, berm_width_m: 4 });
    await build('propose_topsoil_stockpile', { x: 50, y: 155, width: 70, length: 60, lift_height: 5 });
    await build('propose_dump', { x: 330, y: 260, width: 100, length: 90, lift_height: 10 });
    await build('propose_stockpile', { x: 330, y: 140, width: 85, length: 85, lift_height: 10 });
    await build('propose_paf_dump', { x: 330, y: 30, width: 80, length: 75, lift_height: 10 });
    await build('propose_plant', { x: 200, y: 290, width: 70, length: 45, route: 'cil', throughput_tpd: 12000, recovery: 0.92 });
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
    await apiPost('/api/tool', { name: 'buy_equipment', args: { kind: 'truck', count: 4 } });
    await apiPost('/api/command', { text: 'autoblast on' });
    await apiPost('/api/tool', { name: 'strip_topsoil', args: { pit_id: 1, simulated: false } });
    await apiPost('/api/tool', { name: 'strip_overburden', args: { pit_id: 1 } });
    await apiPost('/api/command', { text: 'advance 1.8 d' });
    await apiPost('/api/command', { text: 'speed 18' });
    await apiPost('/api/command', { text: 'start' });

    await cdp.send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'dark' }] });
    await cdp.send('Page.navigate', { url: `${baseUrl}/` });
    await waitFor(`window.__PITCRAFT_AUDIT__?.snapshot()?.excavators?.length >= 2`, 'Mine loaded');
    await sleep(400);

    // ── 1. Phase 13B Lateral Pit Pushback + 3D Network Highlight + Delta Preview ──
    if (!args.skipP1) {
      await cdp.evalJS(`window.__PITCRAFT_AUDIT__.setCamera(200, 195, 100, 130, 55, 135)`);
      await sleep(300);
      await saveShot('01a_pit_before_pushback.png');

      await apiPost('/api/tool', { name: 'control_camera', args: { target: 'pit:1', zoom: 'medium', inspect: true } });
      await sleep(550);
      await saveShot('01b_pit_inspector_network_preview.png');

      await cdp.evalJS(`window.__PITCRAFT_AUDIT__.setCamera(200, 210, 96, 115, 72, 120)`);
      await sleep(250);

      await recordClip('01_pushback_live', 5, async (f) => {
        if (f === 1) {
          await cdp.evalJS(`(() => {
            const dir = document.getElementById('ed-pb-dir');
            const wid = document.getElementById('ed-pb-m');
            if (dir) dir.value = 'north';
            if (wid) wid.value = '25';
            document.getElementById('btn-ed-pit-pushback')?.click();
          })()`);
          await sleep(300);
          await apiPost('/api/command', { text: 'advance 2 h' });
          await sleep(250);
        }
        if (f === 2) await saveShot('01c_pushback_just_triggered.png');
        if (f === 4) {
          await apiPost('/api/command', { text: 'advance 10 h' });
          await sleep(250);
          await saveShot('01d_pushback_excavating_live.png');
        }
      });
    } else {
      await apiPost('/api/tool', { name: 'pushback_pit', args: { pit_id: 1, direction: 'north', expand_m: 25 } });
      await apiPost('/api/command', { text: 'advance 12 h' });
    }

    // ── 2. Phase 13B Lateral Pad Footprint Extension + Live Multi-Bay Dumping ──
    await apiPost('/api/tool', { name: 'control_camera', args: { target: 'dump:3', zoom: 'medium', inspect: true } });
    await sleep(550);
    if (!args.skipP1) await saveShot('02a_stockpile_inspector_network.png');
    await cdp.evalJS(`window.__PITCRAFT_AUDIT__.setCamera(375, 185, 108, 290, 62, 128)`);
    await sleep(250);

    await recordClip('02_pad_extension_dumping', 5, async (f) => {
      if (f === 1) {
        await cdp.evalJS(`(() => {
          const dir = document.getElementById('ed-ext-dir');
          const wid = document.getElementById('ed-ext-m');
          if (dir) dir.value = 'east';
          if (wid) wid.value = '25';
          document.getElementById('btn-ed-dump-ext')?.click();
        })()`);
        await sleep(300);
      }
      if (f === 2) await saveShot('02b_stockpile_extended_immediate.png');
      if (f === 4) {
        await apiPost('/api/command', { text: 'advance 14 h' });
        await sleep(250);
        await saveShot('02c_stockpile_extended_active.png');
      }
    });

    await cdp.evalJS(`document.getElementById('btn-insp-close')?.click()`);
    await sleep(200);

    // ── 3. Phase 13A Seasonal Climate (Monsoon) + 1-in-100-yr Storm Surge ──
    await cdp.evalJS(`window.__PITCRAFT_AUDIT__.setCamera(180, 195, 100, 120, -25, 225)`);
    await sleep(250);
    await saveShot('03a_pre_storm_overview.png');

    await recordClip('03_seasonal_storm_surge', 5, async (f) => {
      if (f === 1) {
        await apiPost('/api/tool', { name: 'set_climate_profile', args: { profile: 'monsoon_tropical' } });
        await apiPost('/api/tool', { name: 'trigger_storm_event', args: { depth_mm: 120.0, duration_hours: 24.0 } });
        await sleep(250);
      }
      if (f === 2) {
        await apiPost('/api/command', { text: 'advance 8 h' });
        await sleep(250);
        await saveShot('03b_storm_surge_8h.png');
      }
      if (f === 4) {
        await cdp.evalJS(`window.__PITCRAFT_AUDIT__.setCamera(165, 175, 96, 130, 55, 145)`);
        await apiPost('/api/command', { text: 'advance 10 h' });
        await sleep(250);
        await saveShot('03c_storm_sump_pond_closeup.png');
      }
    });

    // ── 4. Phase 13A Interactive GoldSim Water Balance Flow Diagram (Dark + Light) ──
    await cdp.evalJS(`document.getElementById('menu-water-diagram')?.click()`);
    await sleep(450);
    await saveShot('04a_water_diagram_dark.png');

    await recordClip('04_water_diagram_hud', 4, async (f) => {
      if (f === 1) {
        await cdp.evalJS(`(() => {
          const nodes = Array.from(document.querySelectorAll('#wb-svg .wb-node'));
          const tsf = nodes.find((n) => (n.dataset.wbTarget || '').includes('tsf')) || nodes[0];
          tsf?.dispatchEvent(new MouseEvent('click', { bubbles: true }));
        })()`);
        await sleep(300);
      }
      if (f === 2) {
        await cdp.evalJS(`(() => {
          const sel = document.getElementById('sel-wb-profile');
          if (sel) { sel.value = 'temperate_seasonal'; sel.dispatchEvent(new Event('change', { bubbles: true })); }
        })()`);
        await sleep(300);
      }
      if (f === 3) {
        await cdp.send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'light' }] });
        await sleep(350);
        await saveShot('04b_water_diagram_light.png');
      }
    });

    await cdp.send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'dark' }] });
    await cdp.evalJS(`document.getElementById('btn-wb-close')?.click(); document.getElementById('btn-insp-close')?.click();`);
    await sleep(250);

    // ── 5. Full-Mine Smooth Overview Motion ──
    await apiPost('/api/tool', { name: 'raise_tsf_dam', args: { tsf_id: 1, raise_m: 3.0, staged: true } });
    await cdp.evalJS(`window.__PITCRAFT_AUDIT__.setCamera(220, 195, 100, 145, -35, 240)`);
    await sleep(350);
    await saveShot('05a_full_mine_overview.png');

    await recordClip('05_full_mine_overview_motion', 5, async (f) => {
      const angle = (f / 5) * 0.35;
      const cx = 220 + Math.sin(angle) * 260;
      const cy = 195 - Math.cos(angle) * 235;
      await cdp.evalJS(`window.__PITCRAFT_AUDIT__.setCamera(220, 195, 100, ${cx.toFixed(1)}, ${cy.toFixed(1)}, 225)`);
    });

    if (demoStream) {
      await new Promise((res) => demoStream.end(res));
      fs.mkdirSync(path.dirname(args.demoPath), { recursive: true });
      await encodeMjpegToWebm(ffmpegBin, demoMjpeg, args.demoPath, FPS);
      try { fs.unlinkSync(demoMjpeg); } catch {}
      console.log(`✅ Combined highlight demo video saved -> ${args.demoPath}`);
    }

    telemetry.consoleErrors = cdp.consoleErrors;
    fs.writeFileSync(path.join(args.outDir, 'telemetry.json'), JSON.stringify(telemetry, null, 2));
    console.log('\n✅ Phase 13A/13B Visual Audit Complete:', args.outDir);
  } finally {
    cdp.close();
    try { chrome.child.kill('SIGTERM'); } catch {}
    try { server.kill('SIGTERM'); } catch {}
  }
}

main().catch((err) => {
  console.error('❌ PHASE 13 AUDIT RECORDER FAILED:\n', err.stack || err.message);
  process.exit(1);
});

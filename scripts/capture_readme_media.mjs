/**
 * PitCraft README Visual Media Capture Script (V63b)
 *
 * Captures small, high-signal, client-data-free visuals into docs/media/ for README.md:
 *   1. docs/media/hero-3d-mine.webp      — Active 3D Gold CIL mine hero view
 *   2. docs/media/blueprint-mentor.webp  — 2D Blueprint Mode + AI Blueprint Mentor review
 *   3. docs/media/subsurface-3d.webp     — Exploration drillholes + 3D Subsurface orebody grade shell
 *   4. docs/media/water-balance.webp     — Interactive GoldSim-style Site Water Balance diagram
 *   5. docs/media/valley-dem.webp        — Rolling Valley DEM (sample_valley.asc) open-pit mine
 *   6. docs/media/pitcraft-tour.gif      — Compact inline-playable animated mine tour (~8-10s)
 *   7. docs/media/pitcraft-demo.mp4      — Crisp short H.264 screen-capture video (~8-10s)
 */

import { spawn, execSync } from 'node:child_process';
import fs from 'node:fs';
import path from 'node:path';
import net from 'node:net';
import {
  cleanupChromeProfile,
  createChromeProfile,
  findChrome,
  findFfmpeg,
  findPython,
  headlessChromeArgs,
  killChild,
} from './_platform.mjs';

const ROOT = process.cwd();
const MEDIA_DIR = path.join(ROOT, 'docs', 'media');
const TMP_DIR = path.join(ROOT, 'scratch', 'readme_media_tmp');
fs.mkdirSync(MEDIA_DIR, { recursive: true });
fs.mkdirSync(TMP_DIR, { recursive: true });

function assert(cond, msg) {
  if (!cond) throw new Error(`README MEDIA CAPTURE FAILED: ${msg}`);
}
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
    this.ws = ws; this.id = 0; this.pending = new Map(); this.listeners = new Map();
    ws.addEventListener('message', (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.id && this.pending.has(msg.id)) {
        const { resolve, reject } = this.pending.get(msg.id);
        this.pending.delete(msg.id);
        if (msg.error) reject(new Error(msg.error.message));
        else resolve(msg.result);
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
  on(method, fn) {
    if (!this.listeners.has(method)) this.listeners.set(method, []);
    this.listeners.get(method).push(fn);
  }
  async evalJS(expression) {
    const r = await this.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error(`JS error: ${r.exceptionDetails.text}`);
    return r.result?.value;
  }
}

function resolveFullFfmpeg() {
  try {
    const cmd = process.platform === 'win32' ? 'where.exe ffmpeg' : 'which ffmpeg';
    const out = execSync(cmd, { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }).trim();
    const first = out.split(/\r?\n/)[0]?.trim();
    if (first && fs.existsSync(first)) return first;
  } catch {}
  return findFfmpeg({ optional: false });
}

function pickH264Args(ffmpeg) {
  let enc = '';
  try { enc = execSync(`"${ffmpeg}" -hide_banner -encoders`, { encoding: 'utf8', stdio: ['ignore', 'pipe', 'ignore'] }); } catch {}
  if (enc.includes('libx264')) return '-c:v libx264 -preset medium -crf 25';
  if (enc.includes('libopenh264')) return '-c:v libopenh264 -b:v 1400k';
  if (enc.includes('h264_mf')) return '-c:v h264_mf -b:v 1400k';
  return '-c:v mpeg4 -q:v 5';
}

function encodeWebp(ffmpeg, pngPath, webpPath, width = 1200, quality = 84) {
  execSync(
    `"${ffmpeg}" -y -threads 2 -i "${pngPath}" -vf "scale=${width}:-2:flags=lanczos" -c:v libwebp -quality ${quality} -compression_level 6 "${webpPath}"`,
    { stdio: 'ignore' }
  );
  return fs.statSync(webpPath).size;
}

async function main() {
  const ffmpeg = resolveFullFfmpeg();
  const h264Args = pickH264Args(ffmpeg);
  console.log(`[ffmpeg] ${ffmpeg} (${h264Args})`);
  const baseUrlFlagIdx = process.argv.indexOf('--base-url');
  const externalBaseUrl = (baseUrlFlagIdx >= 0 && process.argv[baseUrlFlagIdx + 1])
    ? process.argv[baseUrlFlagIdx + 1].replace(/\/+$/, '')
    : '';
  const cdpPort = await getFreePort();
  let baseUrl = externalBaseUrl;
  let srv = null;
  if (!baseUrl) {
    const port = await getFreePort();
    baseUrl = `http://127.0.0.1:${port}`;
    srv = spawn(findPython(ROOT), ['manage.py', 'runserver', `127.0.0.1:${port}`, '--noreload'], {
      cwd: ROOT,
      env: { ...process.env, PITCRAFT_RL_TOOL_PER_MIN: '600', PITCRAFT_RL_CMD_PER_MIN: '600' },
      stdio: 'ignore',
    });
  } else {
    console.log(`[server] Using running preview at ${baseUrl}`);
  }

  let chrome = null;
  let userDataDir = null;
  let cdp = null;
  const errors = [];
  const videoFrames = [];

  try {
    let up = false;
    for (let i = 0; i < 60; i++) {
      try {
        const r = await fetch(`${baseUrl}/api/state`);
        if (r.ok) { up = true; break; }
      } catch {}
      await sleep(200);
    }
    assert(up, 'Django server failed to start');

    const chromeBin = findChrome();
    userDataDir = createChromeProfile('pitcraft-readme-media-');
    chrome = spawn(chromeBin, headlessChromeArgs({ port: cdpPort, width: 1280, height: 800, userDataDir }), {
      stdio: 'ignore',
    });

    let target = null;
    for (let i = 0; i < 60; i++) {
      try {
        const r = await fetch(`http://127.0.0.1:${cdpPort}/json`);
        const list = await r.json();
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
    cdp.on('Console.messageAdded', (p) => {
      if (p.message?.level === 'error') errors.push(`console.error: ${p.message.text}`);
    });

    await cdp.send('Page.navigate', { url: baseUrl });
    await sleep(1600);

    const api = async (url, body) => {
      return cdp.evalJS(`(async () => {
        const c = (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || '';
        const r = await fetch(${JSON.stringify(url)}, {
          method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': c },
          body: JSON.stringify(${JSON.stringify(body)})
        });
        const text = await r.text();
        let j;
        try { j = JSON.parse(text); } catch { j = { ok: false, raw: text }; }
        return { status: r.status, ...j };
      })()`);
    };
    const stage = async (name, args) => {
      const r1 = await api('/api/tool', { name, args });
      assert(r1.ok, `stage ${name} failed: ${JSON.stringify(r1)}`);
      const r2 = await api('/api/tool', { name: 'confirm_build', args: {} });
      assert(r2.ok, `confirm ${name} failed: ${JSON.stringify(r2)}`);
    };
    const dismissModals = async () => {
      await cdp.evalJS(`(() => {
        const em = document.getElementById('event-modal');
        if (em) em.hidden = true;
      })()`);
    };
    const snapStill = async (name) => {
      await dismissModals();
      await sleep(150);
      const png = await cdp.send('Page.captureScreenshot', { format: 'png' });
      const pngPath = path.join(TMP_DIR, `${name}.png`);
      fs.writeFileSync(pngPath, Buffer.from(png.data, 'base64'));
      const webpPath = path.join(MEDIA_DIR, `${name}.webp`);
      const bytes = encodeWebp(ffmpeg, pngPath, webpPath, 1200, 84);
      console.log(`  [still] docs/media/${name}.webp (${(bytes / 1024).toFixed(0)} KB)`);
      return pngPath;
    };
    const pushVideoFrame = async (repeat = 1) => {
      const jpg = await cdp.send('Page.captureScreenshot', { format: 'jpeg', quality: 90 });
      const buf = Buffer.from(jpg.data, 'base64');
      for (let i = 0; i < repeat; i++) videoFrames.push(buf);
    };

    // ── 1. SUBSURFACE 3D OREBODY & DRILLHOLES ────────────────────────────────
    console.log('[1/5] Capturing Subsurface 3D Orebody & Exploration Drillholes...');
    await api('/api/tool', { name: 'set_news_events', args: { enabled: false } });
    await api('/api/tool', { name: 'drill_grid', args: { x: 100, y: 100, width: 160, length: 160, spacing_m: 40, depth_m: 50 } });
    await sleep(800);
    await cdp.evalJS(`document.getElementById('btn-subsurface')?.click()`);
    await sleep(1100);
    // Frame from slightly below & angled so translucent ground + gold MarchingCubes grade shell + drill cores shine
    await cdp.evalJS(`window.__PITCRAFT_AUDIT__.setCamera(185, 185, 84, 345, 50, 126)`);
    await sleep(700);
    await snapStill('subsurface-3d');
    await cdp.evalJS(`document.getElementById('btn-sub-close')?.click()`);
    await sleep(300);

    // ── 2. 2D BLUEPRINT MODE + AI BLUEPRINT MENTOR ───────────────────────────
    console.log('[2/5] Capturing 2D Blueprint Mode + AI Blueprint Mentor...');
    const rM1 = await api('/api/tool', { name: 'start_campaign_mission', args: { mission_id: 'm1_first_gold' } });
    assert(rM1.ok, `start M1 failed: ${JSON.stringify(rM1)}`);
    await api('/api/tool', { name: 'set_news_events', args: { enabled: false } });
    await sleep(600);

    // Drill exploration holes in M1 first so mission & geology are populated cleanly
    await api('/api/tool', { name: 'drill_grid', args: { x: 150, y: 150, width: 90, length: 80, spacing_m: 45, depth_m: 45 } });

    // Build a balanced full-site Gold CIL + TSF + Water layout in 2D Blueprint Mode
    await stage('propose_pit', { x: 155, y: 150, width: 90, length: 80, depth: 25 });
    await stage('propose_topsoil_stockpile', { x: 55, y: 155, width: 60, length: 55, lift_height: 5 });
    await stage('propose_dump', { x: 325, y: 245, width: 85, length: 75, lift_height: 6 });
    await stage('propose_stockpile', { x: 325, y: 140, width: 75, length: 75, lift_height: 10 });
    await stage('propose_haul_road', { points: [[150, 185], [120, 185]] });
    await stage('propose_haul_road', { points: [[250, 185], [295, 185], [295, 280], [320, 280]] });
    await stage('propose_haul_road', { points: [[295, 185], [320, 175]] });
    await stage('propose_plant', { x: 185, y: 275, width: 65, length: 45, route: 'cil', throughput_tpd: 8000, recovery: 0.92 });
    await stage('propose_tsf', { x: 50, y: 265, width: 105, length: 85, dam_height_m: 14 });
    await stage('propose_water_pond', { x: 185, y: 55, width: 60, length: 45, kind: 'contact_pond', depth_m: 6 });
    await stage('propose_conveyor', { stockpile_id: 3, plant_id: 1, points: [[325, 195], [250, 295]] });
    await stage('propose_pipeline', { plant_id: 1, tsf_id: 1, points: [[185, 295], [155, 295]] });
    await stage('propose_water_pipe', { points: [[200, 150], [215, 100]], capacity_m3_day: 4500 });
    await api('/api/tool', { name: 'assign_excavator', args: { pit_id: 1, dump_id: 2, stockpile_id: 3 } });
    await api('/api/tool', { name: 'set_fleet', args: { count: 4 } });
    await api('/api/command', { text: 'autoblast on' });
    await sleep(700);

    // Video Act 1a: clean 2D Blueprint plan (10 frames @ 8fps = 1.25s)
    await pushVideoFrame(10);

    // Open AI Blueprint Mentor and capture still + video Act 1b
    await cdp.evalJS(`document.getElementById('btn-bp-mentor')?.click()`);
    await sleep(700);
    await snapStill('blueprint-mentor');
    await pushVideoFrame(10); // 1.25s
    await cdp.evalJS(`document.getElementById('btn-mentor-close')?.click()`);
    await sleep(250);

    // ── 3. STAGED CONSTRUCTION (VIDEO ACT 2) + ACTIVE HERO MINE (VIDEO ACT 3) ─
    console.log('[3/5] Capturing Staged 3D Construction & Active 3D Hero Mine...');
    await api('/api/tool', { name: 'approve_blueprint', args: { start_sim: false } });
    await sleep(900);
    await api('/api/command', { text: 'advance 52 h' });
    let perfBuild = null;
    for (let i = 0; i < 8; i++) {
      await sleep(350);
      perfBuild = await cdp.evalJS(`window.__PITCRAFT_AUDIT__.perf()`);
      if (perfBuild.constructionRigs >= 1) break;
    }
    assert(perfBuild?.constructionRigs >= 1, 'Expected active construction rigs in staged build');

    // Frame construction crane & scaffolding clearly for Video Act 2 (14 frames @ 8fps = 1.75s)
    await cdp.evalJS(`window.__PITCRAFT_AUDIT__.setCamera(185, 275, 105, 315, 150, 175)`);
    await sleep(450);
    for (let i = 0; i < 14; i++) {
      await pushVideoFrame(1);
      await sleep(160);
    }

    // Complete construction and operate the mine with healthy balanced production (no HALT banners!)
    await api('/api/command', { text: 'advance 5 d' });
    await api('/api/tool', { name: 'strip_topsoil', args: { pit_id: 1, simulated: false } });
    await api('/api/tool', { name: 'strip_overburden', args: { pit_id: 1 } });
    await api('/api/command', { text: 'advance 3 d' });
    await api('/api/command', { text: 'speed 10' });
    await api('/api/command', { text: 'start' });
    await sleep(900);
    await dismissModals();

    // Hero 3D Mine camera framing: pit + excavator + moving haul trucks + waste dump + stockpile + conveyor + CIL plant + TSF + contact pond
    await cdp.evalJS(`window.__PITCRAFT_AUDIT__.setCamera(195, 200, 98, 20, 20, 235)`);
    await sleep(700);
    await snapStill('hero-3d-mine');

    // Video Act 3: smooth sweeping 3D orbit around the live operating mine (32 frames @ 8fps = 4.0s)
    const sweepSteps = 32;
    for (let i = 0; i < sweepSteps; i++) {
      const t = i / (sweepSteps - 1);
      const angle = (-2.36) + t * 1.15; // smooth ~66 deg sweep from SW to SE
      const radius = 250 - Math.sin(t * Math.PI) * 28;
      const cx = 195 + Math.cos(angle) * radius;
      const cy = 200 + Math.sin(angle) * radius;
      const cz = 235 - Math.sin(t * Math.PI) * 32;
      await cdp.evalJS(`window.__PITCRAFT_AUDIT__.setCamera(195, 200, 98, ${cx.toFixed(1)}, ${cy.toFixed(1)}, ${cz.toFixed(1)})`);
      await sleep(120);
      await pushVideoFrame(1);
    }

    // ── 4. SITE WATER BALANCE FLOW DIAGRAM ───────────────────────────────────
    console.log('[4/5] Capturing Site Water Balance Flow Diagram...');
    await api('/api/command', { text: 'pause' });
    await cdp.evalJS(`document.getElementById('menu-water-diagram')?.click()`);
    await sleep(700);
    await snapStill('water-balance');
    await cdp.evalJS(`document.getElementById('btn-wb-close')?.click()`);
    await sleep(300);

    // ── 5. REAL VALLEY DEM TERRAIN ───────────────────────────────────────────
    console.log('[5/5] Capturing Real Rolling Valley DEM Terrain...');
    await api('/api/command', { text: 'reset' });
    await api('/api/tool', { name: 'set_news_events', args: { enabled: false } });
    await api('/api/command', { text: 'dem sample' });
    await sleep(600);
    await stage('propose_pit', { x: 165, y: 160, width: 95, length: 85, depth: 24 });
    await stage('propose_dump', { x: 330, y: 240, width: 85, length: 75, lift_height: 10 });
    await stage('propose_stockpile', { x: 325, y: 130, width: 70, length: 70, lift_height: 10 });
    await stage('propose_haul_road', { points: [[265, 200], [300, 205], [325, 275]] });
    await stage('propose_haul_road', { points: [[300, 205], [320, 165]] });
    await api('/api/tool', { name: 'assign_excavator', args: { pit_id: 1, dump_id: 1, stockpile_id: 2 } });
    await api('/api/tool', { name: 'set_fleet', args: { count: 4 } });
    await api('/api/command', { text: 'autoblast on' });
    await api('/api/command', { text: 'advance 36 h' });
    await sleep(700);
    // Low dramatic 3/4 view across the rolling Valley DEM hills & stepped pit
    await cdp.evalJS(`window.__PITCRAFT_AUDIT__.setCamera(245, 195, 118, 40, 25, 220)`);
    await sleep(700);
    await snapStill('valley-dem');

    assert(errors.length === 0, `Browser errors detected: ${errors.join(' | ')}`);

    // ── ENCODE COMPACT MP4 + INLINE ANIMATED GIF ─────────────────────────────
    console.log(`[Encode] Encoding ${videoFrames.length} frames into MP4 + animated GIF...`);
    const mjpegPath = path.join(TMP_DIR, 'tour_frames.mjpeg');
    fs.writeFileSync(mjpegPath, Buffer.concat(videoFrames));

    const outMp4 = path.join(MEDIA_DIR, 'pitcraft-demo.mp4');
    execSync(
      `"${ffmpeg}" -y -threads 2 -f image2pipe -vcodec mjpeg -r 8 -i "${mjpegPath}" ` +
      `-vf "scale=1200:750:flags=lanczos" ${h264Args} -pix_fmt yuv420p -movflags +faststart -threads 2 "${outMp4}"`,
      { stdio: 'ignore' }
    );
    const mp4Bytes = fs.statSync(outMp4).size;
    console.log(`  [video] docs/media/pitcraft-demo.mp4 (${(mp4Bytes / 1024).toFixed(0)} KB)`);

    const palettePath = path.join(TMP_DIR, 'palette.png');
    const outGif = path.join(MEDIA_DIR, 'pitcraft-tour.gif');
    execSync(
      `"${ffmpeg}" -y -threads 2 -f image2pipe -vcodec mjpeg -r 8 -i "${mjpegPath}" ` +
      `-vf "fps=6,scale=720:-1:flags=lanczos,palettegen=max_colors=128:stats_mode=diff" "${palettePath}"`,
      { stdio: 'ignore' }
    );
    execSync(
      `"${ffmpeg}" -y -threads 2 -f image2pipe -vcodec mjpeg -r 8 -i "${mjpegPath}" -i "${palettePath}" ` +
      `-lavfi "fps=6,scale=720:-1:flags=lanczos[x];[x][1:v]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle" -loop 0 "${outGif}"`,
      { stdio: 'ignore' }
    );
    const gifBytes = fs.statSync(outGif).size;
    console.log(`  [gif]   docs/media/pitcraft-tour.gif (${(gifBytes / 1024).toFixed(0)} KB)`);

    // Extract 3 sanity keyframes from the encoded MP4 for visual verification
    execSync(
      `"${ffmpeg}" -y -threads 2 -i "${outMp4}" -vf "select='eq(n,4)+eq(n,26)+eq(n,54)'" -vsync vfr "${path.join(TMP_DIR, 'mp4_check_%02d.png')}"`,
      { stdio: 'ignore' }
    );

    console.log('\n✅ README MEDIA CAPTURE COMPLETE! (0 browser errors)');
  } finally {
    try { if (cdp?.ws) cdp.ws.close(); } catch {}
    killChild(chrome);
    cleanupChromeProfile(userDataDir);
    if (srv) killChild(srv);
  }
}

main().catch((err) => {
  console.error('❌', err.message || err);
  process.exit(1);
});

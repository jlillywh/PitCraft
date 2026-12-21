#!/usr/bin/env node
/**
 * Automated Student Bug-Bash: Full Playthrough of ALL 4 Campaign Missions
 * (Blueprint -> Mentor Review -> Staged Build -> Operate -> Score & Unlock)
 * + 6 Viewport/Theme Checks (Desktop/Tablet/Phone x Dark/Light)
 * + Refreshed Student-Loop Previews (latest.png + demo.webm).
 */
import { execFileSync, spawn } from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import path from 'node:path';
import process from 'node:process';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');
const OUT_DIR = path.join(ROOT, 'scratch', 'vis_audit', 'bugbash');
const PREV_DIR = '/home/jason/MissionControl/previews/pitcraft';
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function assert(cond, msg) {
  if (!cond) throw new Error(`BUG-BASH FAILED: ${msg}`);
}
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

class CDP {
  constructor(wsUrl) { this.wsUrl = wsUrl; this.id = 0; this.pend = new Map(); this.errors = []; }
  async connect() {
    this.ws = new WebSocket(this.wsUrl);
    await new Promise((r, rej) => { this.ws.addEventListener('open', r, { once: true }); this.ws.addEventListener('error', rej, { once: true }); });
    this.ws.addEventListener('message', (ev) => {
      const m = JSON.parse(ev.data);
      if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') {
        this.errors.push(`console.error: ${m.params.args.map((a) => a.value ?? a.description ?? '').join(' ')}`);
      } else if (m.method === 'Runtime.exceptionThrown') {
        this.errors.push(`exception: ${m.params.exceptionDetails?.exception?.description || m.params.exceptionDetails?.text}`);
      } else if (m.method === 'Log.entryAdded' && m.params.entry?.level === 'error') {
        this.errors.push(`log.error: ${m.params.entry.text}`);
      }
      if (m.id && this.pend.has(m.id)) {
        const p = this.pend.get(m.id); this.pend.delete(m.id);
        m.error ? p.rej(new Error(m.error.message)) : p.res(m.result);
      }
    });
  }
  send(method, params = {}) {
    return new Promise((res, rej) => { const i = ++this.id; this.pend.set(i, { res, rej }); this.ws.send(JSON.stringify({ id: i, method, params })); });
  }
  async evalJS(expr) {
    const r = await this.send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.text || 'JS eval error');
    return r.result?.value;
  }
  close() { try { this.ws?.close(); } catch {} }
}

async function main() {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  fs.mkdirSync(PREV_DIR, { recursive: true });
  // Isolate campaign progress so bug-bash starts cleanly from Mission 1 unlocked
  const progPath = path.join(ROOT, 'saves', 'campaign_progress.json');
  const prevProg = fs.existsSync(progPath) ? fs.readFileSync(progPath, 'utf-8') : null;
  try { fs.unlinkSync(progPath); } catch {}

  const chromeBin = findBin('chromium-', ['chrome-linux64/chrome', 'chrome-linux/chrome']);
  const ffBin = findBin('ffmpeg-', ['ffmpeg-linux']);
  const port = await getPort();
  const srv = spawn(path.join(ROOT, '.venv/bin/python'), ['manage.py', 'runserver', `127.0.0.1:${port}`, '--noreload'], {
    cwd: ROOT, stdio: 'ignore', env: { ...process.env, PITCRAFT_RL_TOOL_PER_MIN: '600', PITCRAFT_RL_CMD_PER_MIN: '600' },
  });
  const baseUrl = `http://127.0.0.1:${port}`;
  await waitHttp(`${baseUrl}/api/state`);
  const cPort = await getPort();
  const chrome = spawn(chromeBin, [
    '--headless=new', '--no-sandbox', '--disable-gpu-sandbox', '--use-gl=angle',
    '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist',
    `--remote-debugging-port=${cPort}`, '--window-size=1280,800', 'about:blank',
  ], { stdio: 'ignore' });
  await waitHttp(`http://127.0.0.1:${cPort}/json/list`);
  const targets = await (await fetch(`http://127.0.0.1:${cPort}/json/list`)).json();
  const cdp = new CDP((targets.find((t) => t.type === 'page') || targets[0]).webSocketDebuggerUrl);

  const demoJpegs = [];
  const captureStage = async (labelName, saveLatest = false) => {
    const j = await cdp.send('Page.captureScreenshot', { format: 'jpeg', quality: 88 });
    demoJpegs.push(Buffer.from(j.data, 'base64'));
    const p = await cdp.send('Page.captureScreenshot', { format: 'png' });
    fs.writeFileSync(path.join(OUT_DIR, `${labelName}.png`), Buffer.from(p.data, 'base64'));
    if (saveLatest) fs.writeFileSync(path.join(PREV_DIR, 'latest.png'), Buffer.from(p.data, 'base64'));
    console.log(`  [shot] ${labelName}.png`);
  };

  try {
    await cdp.connect();
    await cdp.send('Page.enable'); await cdp.send('Runtime.enable'); await cdp.send('Log.enable');
    await cdp.send('Page.addScriptToEvaluateOnNewDocument', {
      source: `window.__REJ__ = []; window.addEventListener('unhandledrejection', (e) => window.__REJ__.push(String(e.reason?.message || e.reason)));`,
    });
    await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false });
    await cdp.send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'dark' }] });

    const waitFor = async (expr, desc, ms = 15000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < ms) { if (await cdp.evalJS(expr)) return; await sleep(120); }
      throw new Error(`Timed out waiting for: ${desc}`);
    };
    const api = (ep, body) => cdp.evalJS(`(async()=>{const c=(document.cookie.match(/csrftoken=([^;]+)/)||[])[1]||"";const r=await fetch(${JSON.stringify(ep)},{method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":c},body:${JSON.stringify(JSON.stringify(body))}});const d=await r.json();return {status:r.status, ...d};})()`);
    const stage = async (name, args) => {
      const r1 = await api('/api/tool', { name, args });
      assert(r1.ok, `${name} propose failed: ${JSON.stringify(r1)}`);
      const r2 = await api('/api/tool', { name: 'confirm_build', args: {} });
      assert(r2.ok, `${name} confirm failed: ${JSON.stringify(r2)}`);
    };

    await cdp.send('Page.navigate', { url: `${baseUrl}/` });
    await waitFor('typeof window.__PITCRAFT_AUDIT__?.setCamera === "function"', 'PitCraft loaded');

    // ── MISSION 1: First Gold Pour Under Budget (AU-EASY-101) ──
    console.log('[Mission 1/4] First Gold Pour Under Budget (Blueprint -> Mentor -> Build -> Score)...');
    const rM1 = await api('/api/tool', { name: 'start_campaign_mission', args: { mission_id: 'm1_first_gold' } });
    assert(rM1.ok, `start M1 failed: ${JSON.stringify(rM1)}`);
    await cdp.send('Page.navigate', { url: `${baseUrl}/` });
    await waitFor('typeof window.__PITCRAFT_AUDIT__?.setCamera === "function"', 'M1 reloaded');
    await sleep(300);

    // Capture Campaign panel shot for Student Loop demo
    await cdp.evalJS(`document.getElementById('btn-campaign')?.click()`);
    await sleep(400);
    await captureStage('01_campaign_missions');
    await cdp.evalJS(`document.getElementById('btn-campaign-close')?.click()`);

    // Lay out lean Heap Leach mine in 2D Blueprint Mode
    await stage('propose_pit', { x: 155, y: 150, width: 85, length: 75, depth: 20 });
    await stage('propose_topsoil_stockpile', { x: 50, y: 155, width: 65, length: 55, lift_height: 5 });
    await stage('propose_dump', { x: 325, y: 245, width: 90, length: 80, lift_height: 10 });
    await stage('propose_stockpile', { x: 325, y: 135, width: 80, length: 80, lift_height: 10 });
    await stage('propose_haul_road', { points: [[150, 185], [120, 185]] });
    await stage('propose_haul_road', { points: [[245, 185], [295, 185], [295, 285], [320, 285]] });
    await stage('propose_haul_road', { points: [[295, 185], [320, 175]] });
    await stage('propose_plant', { x: 190, y: 285, width: 65, length: 45, route: 'heap_leach', throughput_tpd: 4000, recovery: 0.82 });
    await stage('propose_conveyor', { stockpile_id: 3, plant_id: 1, points: [[325, 200], [255, 305]] });
    await api('/api/tool', { name: 'assign_excavator', args: { pit_id: 1, dump_id: 2, stockpile_id: 3 } });
    await api('/api/tool', { name: 'set_fleet', args: { count: 4 } });
    await api('/api/command', { text: 'autoblast on' });
    await sleep(300);
    await captureStage('02_m1_blueprint_2d');

    // Run Friendly AI Blueprint Mentor Review & verify blueprint-bar never stretches or overlaps console
    await cdp.evalJS(`document.getElementById('btn-tutor-mentor')?.click()`);
    await sleep(500);
    const bpGeom = await cdp.evalJS(`(() => {
      const bp = document.getElementById('blueprint-bar')?.getBoundingClientRect();
      const con = document.getElementById('console')?.getBoundingClientRect();
      return { bpH: bp ? Math.round(bp.height) : 0, bpBot: bp ? Math.round(bp.bottom) : 0, conTop: con ? Math.round(con.top) : 9999 };
    })()`);
    assert(bpGeom.bpH <= 84, `blueprint-bar stretched vertically: height=${bpGeom.bpH}px`);
    assert(bpGeom.bpBot <= bpGeom.conTop + 2, `blueprint-bar overlaps console: bpBot=${bpGeom.bpBot} > conTop=${bpGeom.conTop}`);
    await captureStage('03_m1_mentor_review');
    await cdp.evalJS(`document.getElementById('btn-mentor-close')?.click()`);

    // Approve & Build -> advance 12h (Stage 1 Early Works) -> capture -> advance 8d -> score
    assert((await api('/api/tool', { name: 'approve_blueprint', args: { start_sim: false } })).ok, 'approve M1 failed');
    await api('/api/command', { text: 'advance 12 h' });
    await sleep(350);
    await captureStage('04_m1_early_works');

    await api('/api/tool', { name: 'strip_topsoil', args: { pit_id: 1, simulated: false } });
    await api('/api/tool', { name: 'strip_overburden', args: { pit_id: 1 } });
    await api('/api/command', { text: 'advance 10 d' });
    const ev1 = await api('/api/tool', { name: 'evaluate_campaign_mission', args: {} });
    assert(ev1.ok && ev1.result?.completed && ev1.result?.stars >= 2, `M1 scoring failed: ${JSON.stringify(ev1)}`);
    const st1 = await (await fetch(`${baseUrl}/api/state`)).json();
    assert(Math.abs(st1.stats.mass_balance_error_t) < 1e-4, `M1 mass err: ${st1.stats.mass_balance_error_t}`);
    assert(Math.abs(st1.stats.water_balance_error_m3) < 1e-3, `M1 water err: ${st1.stats.water_balance_error_m3}`);
    console.log(`   OK Mission 1: ${ev1.result.stars}/3 stars, unlocked=${ev1.result.unlocked_next}`);

    // Capture live operations + latest.png
    await cdp.evalJS('window.__PITCRAFT_AUDIT__.setCamera(215, 195, 100, 125, -25, 225)');
    await sleep(400);
    await captureStage('05_m1_operations_complete', true);

    // ── MISSION 2: Zero-Discharge Wet Season (Monsoon + Storm Surge) ──
    console.log('[Mission 2/4] Zero-Discharge Wet Season (Monsoon + Storm)...');
    const rM2 = await api('/api/tool', { name: 'start_campaign_mission', args: { mission_id: 'm2_zero_discharge_monsoon' } });
    assert(rM2.ok, `start M2 failed: ${JSON.stringify(rM2)}`);
    await stage('propose_pit', { x: 155, y: 150, width: 85, length: 75, depth: 20 });
    await stage('propose_dump', { x: 325, y: 245, width: 90, length: 80, lift_height: 10 });
    await stage('propose_stockpile', { x: 325, y: 135, width: 80, length: 80, lift_height: 10 });
    await stage('propose_haul_road', { points: [[245, 185], [295, 185], [295, 285], [320, 285]] });
    await stage('propose_haul_road', { points: [[295, 185], [320, 175]] });
    await stage('propose_plant', { x: 190, y: 285, width: 65, length: 45, route: 'heap_leach', throughput_tpd: 4000, recovery: 0.82 });
    await stage('propose_conveyor', { stockpile_id: 2, plant_id: 1, points: [[325, 200], [255, 305]] });
    await stage('propose_water_pond', { x: 50, y: 40, width: 90, length: 75, kind: 'evap_pond', depth_m: 4.5 });
    await stage('propose_water_pipe', { points: [[195, 150], [140, 80]] });
    await stage('propose_pump', { x: 190, y: 148, capacity_m3_day: 6000 });
    await api('/api/tool', { name: 'assign_excavator', args: { pit_id: 1, dump_id: 1, stockpile_id: 2 } });
    await api('/api/tool', { name: 'set_fleet', args: { count: 4 } });
    await api('/api/command', { text: 'autoblast on' });
    await api('/api/tool', { name: 'approve_blueprint', args: { start_sim: false } });
    await api('/api/command', { text: 'advance 4 d' });
    await api('/api/tool', { name: 'trigger_storm_event', args: { depth_mm: 120.0, duration_hours: 24.0 } });
    await api('/api/command', { text: 'advance 8 d' });
    const ev2 = await api('/api/tool', { name: 'evaluate_campaign_mission', args: {} });
    assert(ev2.ok && ev2.result?.completed && ev2.result?.stars >= 2, `M2 scoring failed: ${JSON.stringify(ev2)}`);
    console.log(`   OK Mission 2: ${ev2.result.stars}/3 stars, unlocked=${ev2.result.unlocked_next}`);

    // ── MISSION 3: Hit 12,000 t/d With Your Fleet (Iron + Queue-Aware Dispatch) ──
    console.log('[Mission 3/4] Hit 12,000 t/d With Your Fleet (Iron + Queue-Aware Dispatch)...');
    const rM3 = await api('/api/tool', { name: 'start_campaign_mission', args: { mission_id: 'm3_fleet_throughput' } });
    assert(rM3.ok, `start M3 failed: ${JSON.stringify(rM3)}`);
    await stage('propose_pit', { x: 155, y: 150, width: 90, length: 80, depth: 20 });
    await stage('propose_dump', { x: 280, y: 155, width: 95, length: 85, lift_height: 10 });
    await stage('propose_haul_road', { points: [[250, 190], [275, 190]] });
    await api('/api/tool', { name: 'assign_excavator', args: { pit_id: 1, dump_id: 1 } });
    await api('/api/tool', { name: 'buy_equipment', args: { kind: 'excavator', count: 1 } });
    await api('/api/tool', { name: 'buy_equipment', args: { kind: 'bucket', count: 2 } });
    await api('/api/tool', { name: 'set_fleet', args: { count: 6 } });
    await api('/api/tool', { name: 'set_dispatch_mode', args: { mode: 'queue_aware' } });
    await api('/api/command', { text: 'autoblast on' });
    await api('/api/tool', { name: 'approve_blueprint', args: { start_sim: false } });
    await api('/api/command', { text: 'advance 5 d' });
    const ev3 = await api('/api/tool', { name: 'evaluate_campaign_mission', args: {} });
    assert(ev3.ok && ev3.result?.completed, `M3 scoring failed: ${JSON.stringify(ev3)}`);
    console.log(`   OK Mission 3: ${ev3.result.stars}/3 stars, unlocked=${ev3.result.unlocked_next}`);

    // ── MISSION 4: Close the Mine With Positive NPV (Copper + Progressive Rehab) ──
    console.log('[Mission 4/4] Close the Mine With Positive NPV (Copper + Topsoil Rehab)...');
    const rM4 = await api('/api/tool', { name: 'start_campaign_mission', args: { mission_id: 'm4_positive_npv_closure' } });
    assert(rM4.ok, `start M4 failed: ${JSON.stringify(rM4)}`);
    await stage('propose_pit', { x: 140, y: 155, width: 90, length: 80, depth: 35 });
    await stage('propose_topsoil_stockpile', { x: 40, y: 155, width: 65, length: 55, lift_height: 5 });
    await stage('propose_dump', { x: 325, y: 245, width: 90, length: 80, lift_height: 10 });
    await stage('propose_stockpile', { x: 325, y: 135, width: 80, length: 80, lift_height: 10 });
    await stage('propose_haul_road', { points: [[135, 195], [110, 195]] });
    await stage('propose_haul_road', { points: [[235, 195], [295, 195], [295, 285], [320, 285]] });
    await stage('propose_haul_road', { points: [[295, 195], [320, 175]] });
    await stage('propose_plant', { x: 190, y: 285, width: 65, length: 45, route: 'heap_leach', throughput_tpd: 8000, recovery: 0.80 });
    await stage('propose_conveyor', { stockpile_id: 3, plant_id: 1, points: [[325, 200], [255, 305]] });
    await api('/api/tool', { name: 'assign_excavator', args: { pit_id: 1, dump_id: 2, stockpile_id: 3 } });
    await api('/api/tool', { name: 'buy_equipment', args: { kind: 'excavator', count: 1 } });
    await api('/api/tool', { name: 'set_fleet', args: { count: 5 } });
    await api('/api/command', { text: 'autoblast on' });
    await api('/api/tool', { name: 'approve_blueprint', args: { start_sim: false } });
    await api('/api/command', { text: 'advance 4 d' });
    await api('/api/tool', { name: 'strip_topsoil', args: { pit_id: 1, simulated: false } });
    await api('/api/tool', { name: 'strip_overburden', args: { pit_id: 1 } });
    await api('/api/command', { text: 'advance 16 d' });
    const rRehab = await api('/api/tool', { name: 'rehabilitate_dump', args: { dump_id: 2, fraction: 1.0 } });
    assert(rRehab.ok, `M4 rehab failed: ${JSON.stringify(rRehab)}`);
    const ev4 = await api('/api/tool', { name: 'evaluate_campaign_mission', args: {} });
    assert(ev4.ok && ev4.result?.completed && ev4.result?.stars >= 2, `M4 scoring failed: ${JSON.stringify(ev4)}`);
    console.log(`   OK Mission 4: ${ev4.result.stars}/3 stars`);

    // ── PART B: 6 Viewport/Theme Responsive Layout Checks (Desktop/Tablet/Phone x Dark/Light) ──
    console.log('[Responsive Audit] Checking Desktop/Tablet/Phone x Dark/Light for overflow & overlaps...');
    const combos = [
      { name: 'desktop', w: 1280, h: 800, mobile: false },
      { name: 'tablet', w: 1024, h: 768, mobile: false },
      { name: 'phone', w: 390, h: 844, mobile: true },
    ];
    for (const vp of combos) {
      for (const theme of ['dark', 'light']) {
        await cdp.send('Emulation.setDeviceMetricsOverride', { width: vp.w, height: vp.h, deviceScaleFactor: 1, mobile: vp.mobile });
        await cdp.send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: theme }] });
        await sleep(220);
        const chk = await cdp.evalJS(`(() => ({
          scrollW: document.documentElement.scrollWidth,
          innerW: window.innerWidth,
          rejs: (window.__REJ__ || []).slice(),
        }))()`);
        assert(chk.scrollW <= chk.innerW + 2, `Horizontal overflow on ${vp.name}/${theme}: ${chk.scrollW} > ${chk.innerW}`);
        assert(chk.rejs.length === 0, `Unhandled rejections on ${vp.name}/${theme}: ${chk.rejs.join(', ')}`);
        console.log(`   OK ${vp.name}/${theme} (scrollW=${chk.scrollW}/${chk.innerW}, 0 rejections)`);
      }
    }

    assert(cdp.errors.length === 0, `Console/CSP errors captured: ${cdp.errors.join(' | ')}`);

    // Encode Student Loop demo.webm
    const mjpeg = path.join(OUT_DIR, 'student_loop.tmp.mjpeg');
    const out = fs.createWriteStream(mjpeg);
    for (const jb of demoJpegs) {
      for (let k = 0; k < 5; k++) out.write(jb);
    }
    await new Promise((r) => out.end(r));
    execFileSync(ffBin, ['-y', '-f', 'image2pipe', '-vcodec', 'mjpeg', '-r', '2', '-i', mjpeg, '-c:v', 'libvpx-vp9', '-b:v', '1200k', path.join(PREV_DIR, 'demo.webm')], { stdio: 'ignore' });
    fs.unlinkSync(mjpeg);
    console.log(`\n✅ STUDENT BUG-BASH PASSED ALL 4 CAMPAIGN MISSIONS + 6 VIEWPORT/THEMES (0 errors)!`);
  } finally {
    cdp.close();
    try { chrome.kill('SIGTERM'); } catch {}
    try { srv.kill('SIGTERM'); } catch {}
    if (prevProg !== null) fs.writeFileSync(progPath, prevProg, 'utf-8');
    else try { fs.unlinkSync(progPath); } catch {}
  }
}

main().catch((e) => { console.error('❌', e.stack || e.message); process.exit(1); });

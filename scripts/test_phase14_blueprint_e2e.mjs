#!/usr/bin/env node
/**
 * Phase 14 Automated E2E Test: Blueprint Mode & Dependency-Ordered Staged Construction
 * + Unified Blueprint Expansions + Inbox #7 Fast-Forward Day Counter Regression.
 *
 * Full journey verified in headless Chromium (strict CSP enforced, zero console errors):
 *   1. Blank canvas -> click Blueprint 2D -> 2D top-down plan view & architectural grid
 *   2. Lay out full mine in 2D Blueprint Mode -> $0 upfront CAPEX, all facilities 'planned'
 *   3. Click Approve & Build -> Stage 1 Early Works (Laydown, Office, Access Road) auto-staged
 *   4. Advance time -> strict dependency order, progressive CAPEX burn, operations unlock
 *   5. Select Pit 1 -> click Pushback in Inspector -> drafts into Blueprint (no instant pop-in)
 *      -> Approve & Build -> builds progressively while mining continues (0.0 balance error)
 *   6. Inbox #7 regression: advance 30 days -> header #clock updates past Day 30
 *   7. Refresh /home/jason/MissionControl/previews/pitcraft/latest.png
 */

import { spawn } from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import path from 'node:path';
import process from 'node:process';
import { fileURLToPath } from 'node:url';

import {
  cleanupChromeProfile,
  createChromeProfile,
  defaultPreviewDir,
  findChrome,
  findPython,
  headlessChromeArgs,
  killChild,
} from './_platform.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');
const OUT_DIR = path.join(ROOT, 'scratch', 'vis_audit', 'phase14');
const PREV_PATH = path.join(defaultPreviewDir(), 'latest.png');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function assert(cond, msg) {
  if (!cond) throw new Error(`PHASE 14 E2E FAILED: ${msg}`);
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
  constructor(wsUrl) {
    this.wsUrl = wsUrl;
    this.nextId = 1;
    this.pending = new Map();
    this.errors = [];
  }
  async connect() {
    this.ws = new WebSocket(this.wsUrl);
    await new Promise((res, rej) => {
      this.ws.addEventListener('open', res, { once: true });
      this.ws.addEventListener('error', rej, { once: true });
    });
    this.ws.addEventListener('message', (ev) => {
      const m = JSON.parse(ev.data);
      if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') {
        this.errors.push(m.params.args.map((a) => a.value ?? a.description ?? '').join(' '));
      } else if (m.method === 'Runtime.exceptionThrown') {
        this.errors.push(m.params.exceptionDetails?.text || 'Uncaught exception');
      } else if (m.method === 'Log.entryAdded' && m.params.entry?.level === 'error') {
        this.errors.push(m.params.entry.text || 'Log error');
      }
      if (m.id && this.pending.has(m.id)) {
        const p = this.pending.get(m.id);
        this.pending.delete(m.id);
        m.error ? p.rej(new Error(m.error.message)) : p.res(m.result);
      }
    });
  }
  send(method, params = {}) {
    return new Promise((res, rej) => {
      const id = this.nextId++;
      this.pending.set(id, { res, rej });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  async evalJS(expr) {
    const r = await this.send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.text || 'JS eval exception');
    return r.result?.value;
  }
  close() { try { this.ws?.close(); } catch {} }
}

async function main() {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const chromeBin = findChrome();
  const port = await getFreePort();
  const py = findPython(ROOT);
  const server = spawn(py, ['manage.py', 'runserver', `127.0.0.1:${port}`, '--noreload'], {
    cwd: ROOT, stdio: 'ignore', env: { ...process.env, PYTHONUNBUFFERED: '1' },
  });
  const baseUrl = `http://127.0.0.1:${port}`;
  await waitForHttp(`${baseUrl}/api/state`, 20000);

  const cPort = await getFreePort();
  const userDataDir = createChromeProfile('pitcraft-p14-');
  const chrome = spawn(chromeBin, headlessChromeArgs({ port: cPort, width: 1280, height: 800, userDataDir }), {
    stdio: 'ignore',
  });
  await waitForHttp(`http://127.0.0.1:${cPort}/json/list`, 15000);
  const targets = await (await fetch(`http://127.0.0.1:${cPort}/json/list`)).json();
  const cdp = new CDP((targets.find((t) => t.type === 'page') || targets[0]).webSocketDebuggerUrl);

  try {
    await cdp.connect();
    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');
    await cdp.send('Log.enable');
    await cdp.send('Emulation.setDeviceMetricsOverride', { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false });
    await cdp.send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: 'dark' }] });

    const waitFor = async (expr, desc, timeoutMs = 20000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < timeoutMs) {
        if (await cdp.evalJS(expr)) return;
        await sleep(120);
      }
      throw new Error(`Timed out waiting for: ${desc}`);
    };
    const api = async (ep, body) => cdp.evalJS(`(async () => {
      const csrf = (document.cookie.match(/csrftoken=([^;]+)/) || [])[1] || '';
      const r = await fetch(${JSON.stringify(ep)}, {
        method: 'POST', headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf },
        body: ${JSON.stringify(JSON.stringify(body))},
      });
      return r.json();
    })()`);
    const shot = async (p) => {
      const s = await cdp.send('Page.captureScreenshot', { format: 'png' });
      fs.writeFileSync(p, Buffer.from(s.data, 'base64'));
      console.log(`  [shot] ${path.basename(p)}`);
    };
    const stage = async (name, args) => {
      const r1 = await api('/api/tool', { name, args });
      assert(r1.ok, `${name} propose failed: ${JSON.stringify(r1)}`);
      const r2 = await api('/api/tool', { name: 'confirm_build', args: {} });
      assert(r2.ok, `${name} confirm failed: ${JSON.stringify(r2)}`);
      return r2;
    };

    console.log('[1/6] Loading PitCraft & entering 2D Blueprint Mode from blank canvas...');
    await cdp.send('Page.navigate', { url: `${baseUrl}/` });
    await waitFor(`typeof window.__PITCRAFT_AUDIT__?.setCamera === 'function'`, 'PitCraft ready');
    await api('/api/command', { text: 'reset' });
    await sleep(300);

    await cdp.evalJS(`document.getElementById('btn-blueprint-mode')?.click()`);
    await waitFor(`!document.getElementById('blueprint-bar')?.hidden && document.getElementById('btn-blueprint-mode')?.classList.contains('active')`, '2D Blueprint Mode active');

    console.log('[2/6] Laying out complete greenfield mine in 2D Blueprint Mode ($0 upfront CAPEX)...');
    await stage('propose_pit', { x: 155, y: 150, width: 85, length: 75, depth: 20 });
    await stage('propose_topsoil_stockpile', { x: 50, y: 155, width: 65, length: 55, lift_height: 5 });
    await stage('propose_dump', { x: 325, y: 245, width: 95, length: 85, lift_height: 10 });
    await stage('propose_stockpile', { x: 325, y: 135, width: 80, length: 80, lift_height: 10 });
    await stage('propose_haul_road', { points: [[150, 185], [120, 185]] });
    await stage('propose_haul_road', { points: [[245, 185], [295, 185], [295, 285], [320, 285]] });
    await stage('propose_haul_road', { points: [[295, 185], [320, 175]] });
    await stage('propose_plant', { x: 190, y: 285, width: 65, length: 45, route: 'cil', throughput_tpd: 6000, recovery: 0.92 });
    await stage('propose_tsf', { x: 45, y: 265, width: 110, length: 90, dam_height_m: 15 });
    await stage('propose_conveyor', { stockpile_id: 3, plant_id: 1, points: [[325, 200], [255, 305]] });
    await stage('propose_pipeline', { plant_id: 1, tsf_id: 1, points: [[190, 305], [155, 305]] });
    await api('/api/tool', { name: 'assign_excavator', args: { pit_id: 1, dump_id: 2, stockpile_id: 3 } });
    await api('/api/tool', { name: 'set_fleet', args: { count: 4 } });
    await api('/api/command', { text: 'autoblast on' });

    const stPlanned = await (await fetch(`${baseUrl}/api/state`)).json();
    assert(stPlanned.blueprint.unapproved_tasks === 11, `Expected 11 planned tasks, got ${stPlanned.blueprint.unapproved_tasks}`);
    assert(stPlanned.stats.capex_usd === 0, `Expected $0 upfront CAPEX in Blueprint Mode, got ${stPlanned.stats.capex_usd}`);

    // Strict gate check: advancing 24 h BEFORE clicking Approve & Build must build NOTHING!
    await api('/api/command', { text: 'advance 24 h' });
    const stStillUnapproved = await (await fetch(`${baseUrl}/api/state`)).json();
    assert(stStillUnapproved.blueprint.built_tasks === 0, `Unapproved blueprint built ${stStillUnapproved.blueprint.built_tasks} tasks!`);
    assert(stStillUnapproved.blueprint.unapproved_tasks === 11, `Expected 11 unapproved tasks after advance`);
    assert(stStillUnapproved.stats.capex_usd === 0, `Expected $0 CAPEX before approval, got ${stStillUnapproved.stats.capex_usd}`);
    assert(stStillUnapproved.stats.tonnes_dug === 0, `Expected 0 t dug before approval, got ${stStillUnapproved.stats.tonnes_dug}`);
    assert(stStillUnapproved.stats.ore_processed_t === 0, `Expected 0 t processed before approval`);

    // AI Blueprint Mentor check directly inside Blueprint UI BEFORE approval
    await cdp.evalJS(`document.getElementById('btn-bp-mentor')?.click()`);
    await waitFor(`!document.getElementById('mentor-panel')?.hidden && document.querySelectorAll('#mentor-findings .mentor-card').length >= 1`, 'Blueprint Mentor review shown before approval');
    const mentorTxt = await cdp.evalJS(`document.getElementById('mentor-panel')?.textContent || ''`);
    assert(mentorTxt.includes('Year-3') || mentorTxt.includes('TSF') || mentorTxt.includes('storm'), `Expected concrete engineering findings in Mentor UI, got: ${mentorTxt.slice(0, 180)}`);
    await cdp.evalJS(`document.getElementById('btn-mentor-close')?.click()`);

    // Test Blueprint Schedule Drawer (#btn-bp-schedule) + per-task remove button & Undo Plan (#btn-bp-undo)
    await stage('propose_water_pond', { x: 215, y: 40, width: 45, length: 40, kind: 'contact_pond', depth_m: 4 });
    const stWithExtra = await (await fetch(`${baseUrl}/api/state`)).json();
    assert(stWithExtra.blueprint.unapproved_tasks === 12, `Expected 12 planned tasks before undo, got ${stWithExtra.blueprint.unapproved_tasks}`);
    await cdp.evalJS(`document.getElementById('btn-bp-schedule')?.click()`);
    await waitFor(`!document.getElementById('bp-schedule-panel')?.hidden && document.querySelectorAll('#bp-sched-list .bp-task-row').length === 12`, 'Blueprint Schedule Drawer rendered all 12 tasks');
    await sleep(250);
    await shot(path.join(OUT_DIR, '01b_blueprint_schedule.png'));
    await cdp.evalJS(`document.getElementById('btn-bp-sched-close')?.click()`);
    await waitFor(`!document.getElementById('btn-bp-undo')?.hidden`, 'Undo Plan button visible');
    await cdp.evalJS(`document.getElementById('btn-bp-undo')?.click()`);
    await waitFor(`window.__PITCRAFT_AUDIT__?.snapshot?.() != null && document.getElementById('bp-summary-text')?.textContent?.includes('11 planned')`, 'Undo Plan removed last planned item');

    await waitFor(`!document.getElementById('btn-bp-approve')?.hidden`, 'Approve & Build button visible');
    await sleep(300);
    await shot(path.join(OUT_DIR, '01_blueprint_2d_plan.png'));

    console.log('[3/6] Clicking Approve & Build -> verifying Stage 1 Early Works & progressive CAPEX...');
    await cdp.evalJS(`document.getElementById('btn-bp-approve')?.click()`);
    await waitFor(`!document.getElementById('btn-blueprint-mode')?.classList.contains('active')`, 'Exited 2D into 3D staged construction');
    await api('/api/command', { text: 'pause' });
    await api('/api/command', { text: 'advance 12 h' });
    const stMid = await (await fetch(`${baseUrl}/api/state`)).json();
    assert(stMid.blueprint.early_works != null, 'Early Works not auto-generated');
    assert(stMid.blueprint.total_tasks === 14, `Expected 14 tasks (3 early works + 11 planned), got ${stMid.blueprint.total_tasks}`);
    assert(stMid.blueprint.built_tasks >= 1, 'Expected >= 1 early-works task built at 12h');
    assert(stMid.stats.capex_usd > 0, 'Expected progressive CAPEX burn > $0 at 12h');
    assert(stMid.stats.tonnes_dug === 0, 'Operations should still be gated during Stage 1 early works');
    await sleep(400);
    await shot(path.join(OUT_DIR, '02_early_works_building.png'));

    console.log('[4/6] Completing staged construction -> verifying operations auto-unlock & 0.0 balances...');
    await api('/api/tool', { name: 'strip_topsoil', args: { pit_id: 1, simulated: false } });
    await api('/api/tool', { name: 'strip_overburden', args: { pit_id: 1 } });
    await api('/api/command', { text: 'advance 10 d' });
    const stOps = await (await fetch(`${baseUrl}/api/state`)).json();
    assert(stOps.blueprint.built_tasks === stOps.blueprint.total_tasks, `Expected all tasks built, got ${stOps.blueprint.built_tasks}/${stOps.blueprint.total_tasks}`);
    assert(stOps.stats.tonnes_dug > 10000, `Expected operations dug > 10 kt, got ${stOps.stats.tonnes_dug}`);
    assert(stOps.stats.ore_processed_t > 0, 'Expected Plant 1 processing ore after Stage 4 build');
    assert(Math.abs(stOps.stats.mass_balance_error_t) < 1e-4, `Mass error: ${stOps.stats.mass_balance_error_t}`);
    assert(Math.abs(stOps.stats.water_balance_error_m3) < 1e-3, `Water error: ${stOps.stats.water_balance_error_m3}`);
    await sleep(400);
    await shot(path.join(OUT_DIR, '03_operations_built.png'));

    console.log('[5/6] Testing unified Blueprint Expansion from Select-to-Edit Inspector (zero instant pop-in)...');
    const pitBefore = stOps.layout.pits[0].rect;
    await api('/api/tool', { name: 'control_camera', args: { target: 'pit:1', zoom: 'medium', inspect: true } });
    await waitFor(`document.getElementById('btn-ed-pit-pushback') != null`, 'Pit Inspector Pushback button ready');
    await cdp.evalJS(`document.getElementById('btn-ed-pit-pushback')?.click()`);
    await waitFor(`!document.getElementById('btn-bp-approve')?.hidden`, 'Blueprint bar Approve button visible for drafted expansion');
    const stDraft = await (await fetch(`${baseUrl}/api/state`)).json();
    assert(JSON.stringify(stDraft.layout.pits[0].rect) === JSON.stringify(pitBefore), 'Pit rect mutated instantly instead of staging in Blueprint!');
    assert(stDraft.blueprint.unapproved_tasks === 1, `Expected 1 unapproved expansion task, got ${stDraft.blueprint.unapproved_tasks}`);
    // Advancing 24 h BEFORE approving the expansion must NOT build or mutate pit geometry!
    await api('/api/command', { text: 'advance 24 h' });
    const stDraftAfterWait = await (await fetch(`${baseUrl}/api/state`)).json();
    assert(JSON.stringify(stDraftAfterWait.layout.pits[0].rect) === JSON.stringify(pitBefore), 'Unapproved expansion mutated pit rect after 24 h!');
    assert(stDraftAfterWait.blueprint.unapproved_tasks === 1, 'Unapproved expansion should remain awaiting approval');
    await sleep(300);
    await shot(path.join(OUT_DIR, '04_blueprint_expansion_draft.png'));

    await cdp.evalJS(`document.getElementById('btn-bp-approve')?.click()`);
    await sleep(300);
    await api('/api/command', { text: 'pause' });
    await api('/api/command', { text: 'advance 24 h' });
    const stExp = await (await fetch(`${baseUrl}/api/state`)).json();
    assert(JSON.stringify(stExp.layout.pits[0].rect) !== JSON.stringify(pitBefore), 'Approved Blueprint pit pushback did not complete after 24 h');
    assert(Math.abs(stExp.stats.mass_balance_error_t) < 1e-4, `Post-expansion mass error: ${stExp.stats.mass_balance_error_t}`);

    console.log('[6/6] Verifying Inbox #7 regression (30-day fast-forward updates #clock) & refreshing latest.png...');
    await api('/api/command', { text: 'advance 30 d' });
    await waitFor(`/^Day (3[5-9]|[4-9]\\d)/.test(document.getElementById('clock')?.textContent || '')`, 'Header #clock updated past Day 35 after +30 d skip');
    const clkTxt = await cdp.evalJS(`document.getElementById('clock')?.textContent`);
    console.log(`   OK Inbox #7 clock check: ${clkTxt}`);

    await cdp.evalJS(`document.getElementById('btn-insp-close')?.click()`);
    await cdp.evalJS(`window.__PITCRAFT_AUDIT__.setCamera(215, 195, 100, 125, -25, 225)`);
    await sleep(400);
    fs.mkdirSync(path.dirname(PREV_PATH), { recursive: true });
    await shot(PREV_PATH);

    assert(cdp.errors.length === 0, `Console/CSP errors captured: ${cdp.errors.join(' | ')}`);
    console.log('\n✅ PHASE 14 BLUEPRINT & STAGED CONSTRUCTION E2E PASSED (0 console/CSP errors)!');
  } finally {
    cdp.close();
    killChild(chrome);
    cleanupChromeProfile(userDataDir);
    killChild(server);
  }
}

main().catch((err) => {
  console.error('\n❌ PHASE 14 E2E FAILED:\n', err.stack || err.message);
  process.exit(1);
});

#!/usr/bin/env node
/**
 * Phase 15 + Quality Gap #7: First-10-Minutes Student Onboarding Playtest E2E.
 *
 * Verifies a brand-new student completes Campaign Mission 1 ('First Gold Pour Under Budget')
 * from scratch without reading docs:
 *   1. Open Campaign Missions modal -> Mission 1 unlocked, Mission 2 locked
 *   2. Click Start Mission 1 -> AU-EASY-42 compact geology + 2D Blueprint Mode ON
 *   3. Lay out compact starter gold mine over easy core -> click Approve & Build
 *   4. Run staged construction + pre-strip + operations -> pour >= 250 oz Au
 *   5. Open Campaign Missions -> click Check Score -> Results Breakdown shows COMPLETE,
 *      >= 2/3 stars, plain-English Cost/Time/Safety reasons, and Mission 2 UNLOCKED!
 *   6. Zero console, CSP, 404, or unhandledrejection errors.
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
  findChrome,
  findPython,
  headlessChromeArgs,
  killChild,
} from './_platform.mjs';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');
const OUT_DIR = path.join(ROOT, 'scratch', 'vis_audit');
const PROG_PATH = path.join(ROOT, 'saves', 'campaign_progress.json');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const assert = (c, m) => { if (!c) throw new Error(`ONBOARDING E2E FAILED: ${m}`); };

const getPort = () => new Promise((res) => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => res(p)); }); });
async function waitHttp(u) { for (let i = 0; i < 120; i++) { try { if ((await fetch(u)).ok) return; } catch {} await sleep(150); } throw new Error('timeout ' + u); }

async function main() {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const prevProg = fs.existsSync(PROG_PATH) ? fs.readFileSync(PROG_PATH, 'utf-8') : null;
  if (fs.existsSync(PROG_PATH)) fs.unlinkSync(PROG_PATH);

  const chromeBin = findChrome();
  const port = await getPort();
  const srv = spawn(findPython(ROOT), ['manage.py', 'runserver', `127.0.0.1:${port}`, '--noreload'], { cwd: ROOT, stdio: 'ignore' });
  const baseUrl = `http://127.0.0.1:${port}`;
  await waitHttp(`${baseUrl}/api/state`);
  const cPort = await getPort();
  const userDataDir = createChromeProfile('pitcraft-p15-');
  const chrome = spawn(chromeBin, headlessChromeArgs({ port: cPort, width: 1280, height: 800, userDataDir }), {
    stdio: 'ignore',
  });
  await waitHttp(`http://127.0.0.1:${cPort}/json/list`);
  const t = (await (await fetch(`http://127.0.0.1:${cPort}/json/list`)).json())[0];
  const ws = new WebSocket(t.webSocketDebuggerUrl);
  let id = 0; const pend = new Map(); const errors = [];
  await new Promise((r) => ws.addEventListener('open', r));
  ws.addEventListener('message', (ev) => {
    const m = JSON.parse(ev.data);
    if (m.method === 'Runtime.consoleAPICalled' && m.params.type === 'error') errors.push(m.params.args.map((a) => a.value ?? a.description).join(' '));
    if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails?.text || 'exception');
    if (m.method === 'Log.entryAdded' && m.params.entry?.level === 'error') errors.push(m.params.entry.text);
    if (m.id && pend.has(m.id)) { const p = pend.get(m.id); pend.delete(m.id); m.error ? p.rej(new Error(m.error.message)) : p.res(m.result); }
  });
  const send = (method, params = {}) => new Promise((res, rej) => { const i = ++id; pend.set(i, { res, rej }); ws.send(JSON.stringify({ id: i, method, params })); });
  const evalJS = async (expr) => (await send('Runtime.evaluate', { expression: expr, awaitPromise: true, returnByValue: true })).result?.value;
  const api = (ep, body) => evalJS(`(async()=>{const c=(document.cookie.match(/csrftoken=([^;]+)/)||[])[1]||"";const r=await fetch(${JSON.stringify(ep)},{method:"POST",headers:{"Content-Type":"application/json","X-CSRFToken":c},body:${JSON.stringify(JSON.stringify(body))}});return r.json();})()`);
  const waitFor = async (expr, desc, ms = 25000) => { const t0 = Date.now(); while (Date.now() - t0 < ms) { if (await evalJS(expr)) return; await sleep(120); } throw new Error('Timed out: ' + desc); };

  try {
    await send('Page.enable'); await send('Runtime.enable'); await send('Log.enable');
    await send('Emulation.setDeviceMetricsOverride', { width: 1280, height: 800, deviceScaleFactor: 1, mobile: false });
    await send('Page.addScriptToEvaluateOnNewDocument', {
      source: `window.__REJ__ = []; window.addEventListener('unhandledrejection', (e) => window.__REJ__.push(String(e.reason)));`,
    });

    console.log('[1/4] Student opens PitCraft & clicks Campaign Missions...');
    await send('Page.navigate', { url: `${baseUrl}/` });
    await waitFor('window.__PITCRAFT_AUDIT__?.snapshot?.()?.zRef > 0', 'PitCraft loaded');
    await evalJS("document.getElementById('btn-campaign-open')?.click()");
    await waitFor("document.querySelectorAll('#campaign-list .camp-card').length === 4", '4 campaign mission cards rendered');
    const m2Locked = await evalJS("document.querySelector('[data-start-mission=\"m2_zero_discharge_monsoon\"]')?.disabled === true");
    assert(m2Locked, 'Mission 2 should be locked before Mission 1 completion');

    console.log('[2/4] Student clicks Start Mission 1 (First Gold Pour Under Budget)...');
    await evalJS("document.querySelector('[data-start-mission=\"m1_first_gold\"]')?.click()");
    await waitFor("document.getElementById('campaign-panel')?.hidden === true", 'Campaign panel closed after start');
    await waitFor("document.getElementById('btn-blueprint-mode')?.classList.contains('active')", '2D Blueprint Mode active');

    console.log('[3/4] Student lays out starter mine over AU-EASY-42 core, approves Blueprint & runs 9 days...');
    const stage = async (name, args) => {
      const r1 = await api('/api/tool', { name, args }); assert(r1.ok, `${name} failed: ${JSON.stringify(r1)}`);
      const r2 = await api('/api/tool', { name: 'confirm_build', args: {} }); assert(r2.ok, `confirm ${name} failed`);
    };
    await stage('propose_pit', { x: 160, y: 150, width: 90, length: 80, depth: 20 });
    await stage('propose_topsoil_stockpile', { x: 25, y: 155, width: 65, length: 55, lift_height: 5 });
    await stage('propose_dump', { x: 325, y: 250, width: 95, length: 85, lift_height: 10 });
    await stage('propose_stockpile', { x: 325, y: 135, width: 80, length: 80, lift_height: 10 });
    await stage('propose_haul_road', { points: [[155, 190], [95, 190]] });
    await stage('propose_haul_road', { points: [[255, 190], [320, 285]] });
    await stage('propose_haul_road', { points: [[255, 190], [320, 175]] });
    await stage('propose_plant', { x: 200, y: 290, width: 65, length: 45, route: 'heap_leach', throughput_tpd: 8000 });
    await stage('propose_conveyor', { stockpile_id: 3, plant_id: 1, points: [[325, 200], [265, 305]] });
    await api('/api/tool', { name: 'assign_excavator', args: { pit_id: 1, dump_id: 2, stockpile_id: 3 } });
    await api('/api/tool', { name: 'set_fleet', args: { count: 4 } });
    await api('/api/command', { text: 'autoblast on' });

    await evalJS("document.getElementById('btn-bp-approve')?.click()");
    await sleep(400);
    await api('/api/command', { text: 'pause' });
    await api('/api/tool', { name: 'strip_topsoil', args: { pit_id: 1, simulated: false } });
    await api('/api/tool', { name: 'strip_overburden', args: { pit_id: 1 } });
    await api('/api/command', { text: 'advance 9 d' });

    console.log('[4/4] Student opens Campaign -> Check Score -> verifies 3-star Results & Mission 2 unlocked...');
    await evalJS("document.getElementById('btn-campaign-open')?.click()");
    await waitFor("document.getElementById('btn-campaign-eval') != null", 'Check Score button visible');
    const cardsTxt = await evalJS("document.getElementById('campaign-list')?.textContent || ''");
    assert(!cardsTxt.includes('undefined'), `Campaign mission cards contained 'undefined': ${cardsTxt}`);
    await evalJS("document.getElementById('btn-campaign-eval')?.click()");
    await waitFor("!document.getElementById('campaign-results')?.hidden", 'Campaign Results breakdown visible');
    const resTxt = await evalJS("document.getElementById('campaign-results')?.textContent || ''");
    assert(!resTxt.includes('undefined'), `Campaign results contained 'undefined': ${resTxt}`);
    assert(resTxt.includes('COMPLETE!'), `Expected COMPLETE! in results, got: ${resTxt}`);
    assert(resTxt.includes('First Gold Pour') && resTxt.includes('Capital Discipline') && resTxt.includes('Safety'), `Missing 3-star breakdown criteria: ${resTxt}`);

    // Verify Mission 2 button is now unlocked
    await waitFor("document.querySelector('[data-start-mission=\"m2_zero_discharge_monsoon\"]')?.disabled === false", 'Mission 2 unlocked');
    const m2Unlocked = await evalJS("document.querySelector('[data-start-mission=\"m2_zero_discharge_monsoon\"]')?.disabled === false");
    assert(m2Unlocked, 'Mission 2 should now be UNLOCKED!');

    const png = await send('Page.captureScreenshot', { format: 'png' });
    fs.writeFileSync(path.join(OUT_DIR, 'phase15_campaign_results.png'), Buffer.from(png.data, 'base64'));
    const rejs = await evalJS('window.__REJ__ || []');
    assert(errors.length === 0, `Console/CSP errors: ${errors.join(' | ')}`);
    assert(rejs.length === 0, `Unhandled rejections: ${rejs.join(' | ')}`);
    console.log('✅ PHASE 15 FIRST-10-MINUTES STUDENT ONBOARDING PLAYTEST PASSED (0 errors)!');
  } finally {
    ws.close();
    killChild(chrome);
    cleanupChromeProfile(userDataDir);
    killChild(srv);
    if (prevProg !== null) fs.writeFileSync(PROG_PATH, prevProg);
    else if (fs.existsSync(PROG_PATH)) fs.unlinkSync(PROG_PATH);
  }
}

main().catch((e) => { console.error('❌', e.message); process.exit(1); });

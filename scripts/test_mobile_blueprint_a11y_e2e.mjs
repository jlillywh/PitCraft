#!/usr/bin/env node
/**
 * Stage V54: Mobile-First (390x844 Phone + 1024x768 Tablet, Dark & Light)
 * Blueprint Bar, Schedule, Mentor, Campaign, Water Diagram, Save Panel & A11y Audit.
 *
 * Verifies:
 *   - Zero console / JS / HTTP errors
 *   - Zero horizontal page overflow (scrollWidth <= innerWidth)
 *   - Blueprint bar sits cleanly above #console with tappable buttons & readable width (>= 300px on phone)
 *   - All 5 modal dialogs (#bp-schedule-panel, #mentor-panel, #campaign-panel, #water-diagram-panel, #save-panel)
 *     render cleanly within the viewport (no 48px squish bug, no offscreen clipping, aligned single-row headers)
 *   - Escape key closes every open modal including #save-panel
 *   - Saves screenshots for visual inspection when --screenshots <dir> is provided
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
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

const ssIdx = process.argv.indexOf('--screenshots');
const SS_DIR = ssIdx >= 0 ? process.argv[ssIdx + 1] : null;
if (SS_DIR) fs.mkdirSync(SS_DIR, { recursive: true });

function assert(cond, msg) {
  if (!cond) throw new Error(`MOBILE BLUEPRINT A11Y AUDIT FAILED: ${msg}`);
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
  constructor(wsUrl) { this.wsUrl = wsUrl; this.id = 0; this.pending = new Map(); this.listeners = new Map(); }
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
  on(method, fn) { if (!this.listeners.has(method)) this.listeners.set(method, []); this.listeners.get(method).push(fn); }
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
  async screenshot(name) {
    if (!SS_DIR) return;
    const res = await this.send('Page.captureScreenshot', { format: 'png' });
    fs.writeFileSync(path.join(SS_DIR, name), Buffer.from(res.data, 'base64'));
  }
  close() { try { this.ws?.close(); } catch {} }
}

async function main() {
  const port = await getFreePort();
  const py = findPython(ROOT);
  const server = spawn(py, ['manage.py', 'runserver', `127.0.0.1:${port}`, '--noreload'], {
    cwd: ROOT, stdio: 'ignore', env: { ...process.env, PYTHONUNBUFFERED: '1' },
  });
  const baseUrl = `http://127.0.0.1:${port}`;
  await waitForHttp(`${baseUrl}/api/state`, 20000);

  const cPort = await getFreePort();
  const userDataDir = createChromeProfile('pitcraft-v54-mobile-');
  const chrome = spawn(findChrome(), headlessChromeArgs({ port: cPort, width: 390, height: 844, userDataDir }), {
    stdio: 'ignore',
  });
  await waitForHttp(`http://127.0.0.1:${cPort}/json/list`, 15000);
  const targets = await (await fetch(`http://127.0.0.1:${cPort}/json/list`)).json();
  const cdp = new CDP((targets.find((t) => t.type === 'page') || targets[0]).webSocketDebuggerUrl);
  const errors = [];

  try {
    await cdp.connect();
    await cdp.send('Page.enable');
    await cdp.send('Runtime.enable');
    await cdp.send('Network.enable');

    cdp.on('Runtime.exceptionThrown', (p) => errors.push(`JS Exception: ${p.exceptionDetails?.exception?.description || p.exceptionDetails?.text}`));
    cdp.on('Runtime.consoleAPICalled', (p) => {
      if (p.type === 'error') errors.push(`Console error: ${(p.args || []).map((a) => a.value ?? a.description ?? '').join(' ')}`);
    });
    cdp.on('Network.responseReceived', (p) => {
      if (p.response.status >= 400 && !p.response.url.endsWith('/favicon.ico')) {
        errors.push(`HTTP ${p.response.status}: ${p.response.url}`);
      }
    });

    const waitFor = async (expr, desc, timeoutMs = 20000) => {
      const t0 = Date.now();
      while (Date.now() - t0 < timeoutMs) {
        if (await cdp.evalJS(expr)) return;
        await sleep(100);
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

    const cases = [
      { name: 'phone_dark', w: 390, h: 844, mobile: true, theme: 'dark', minW: 320 },
      { name: 'phone_light', w: 390, h: 844, mobile: true, theme: 'light', minW: 320 },
      { name: 'tablet_dark', w: 1024, h: 768, mobile: false, theme: 'dark', minW: 420 },
      { name: 'tablet_light', w: 1024, h: 768, mobile: false, theme: 'light', minW: 420 },
    ];

    for (let ci = 0; ci < cases.length; ci++) {
      const c = cases[ci];
      await cdp.send('Emulation.setDeviceMetricsOverride', {
        width: c.w, height: c.h, deviceScaleFactor: 1, mobile: c.mobile,
      });
      await cdp.send('Emulation.setEmulatedMedia', {
        features: [{ name: 'prefers-color-scheme', value: c.theme }],
      });
      await cdp.send('Page.navigate', { url: `${baseUrl}/` });
      await waitFor(`typeof window.__PITCRAFT_AUDIT__?.snapshot === 'function'`, `${c.name} load`);
      await sleep(250);

      if (ci === 0) {
        // Set up Blueprint 2D mode with 1 planned pit + 1 planned dump
        await apiPost('/api/tool', { name: 'set_blueprint_mode', args: { enabled: true } });
        await apiPost('/api/tool', { name: 'propose_pit', args: { x: 180, y: 180, width: 70, length: 60, depth: 15 } });
        await apiPost('/api/tool', { name: 'confirm_build', args: {} });
        await apiPost('/api/tool', { name: 'propose_dump', args: { x: 310, y: 180, width: 70, length: 60 } });
        await apiPost('/api/tool', { name: 'confirm_build', args: {} });
      }

      await waitFor(`!document.getElementById('blueprint-bar')?.hidden`, `${c.name} blueprint-bar visible`);
      await sleep(250);

      // 1. Check Blueprint bar geometry, console clearance, and feedback-strip clearance
      const bpGeom = await cdp.evalJS(`(() => {
        const rect = (id) => {
          const el = document.getElementById(id);
          if (!el || el.hidden) return null;
          const b = el.getBoundingClientRect();
          return { left: b.left, right: b.right, top: b.top, bottom: b.bottom, width: b.width, height: b.height };
        };
        return {
          scrollW: document.documentElement.scrollWidth,
          innerW: window.innerWidth,
          innerH: window.innerHeight,
          bp: rect('blueprint-bar'),
          con: rect('console'),
          fb: rect('feedback-strip'),
          tb: rect('toolbar'),
          st: rect('stats'),
        };
      })()`);
      assert(bpGeom.scrollW <= bpGeom.innerW + 2, `[${c.name}] Horizontal overflow: ${bpGeom.scrollW} > ${bpGeom.innerW}`);
      assert(bpGeom.bp && bpGeom.bp.width >= c.minW, `[${c.name}] Blueprint bar too narrow: ${bpGeom.bp?.width}px`);
      assert(bpGeom.bp.left >= 0 && bpGeom.bp.right <= bpGeom.innerW + 2, `[${c.name}] Blueprint bar clipped horizontally`);
      assert(bpGeom.bp.bottom <= bpGeom.con.top + 2, `[${c.name}] Blueprint bar overlaps console (bp.bottom=${bpGeom.bp.bottom} > con.top=${bpGeom.con.top})`);
      if (c.mobile && bpGeom.fb && bpGeom.tb && bpGeom.st) {
        assert(bpGeom.fb.top >= Math.max(bpGeom.tb.bottom, bpGeom.st.bottom) - 2,
          `[${c.name}] Feedback strip overlaps collapsed top corner pills (fb.top=${bpGeom.fb.top}, tb.bottom=${bpGeom.tb.bottom}, st.bottom=${bpGeom.st.bottom})`);
      }
      if (c.name === 'phone_dark' || c.name === 'tablet_dark') {
        await cdp.screenshot(`${c.name}_blueprint.png`);
      }

      const checkModal = async (openExpr, panelId, shotName = null, minWidthOverride = null) => {
        await cdp.evalJS(openExpr);
        await waitFor(`!document.getElementById('${panelId}')?.hidden`, `${c.name} ${panelId} open`);
        await sleep(250);
        const m = await cdp.evalJS(`(() => {
          const el = document.getElementById('${panelId}');
          const r = el.getBoundingClientRect();
          const hdr = el.querySelector('.panel-head');
          const hr = hdr ? hdr.getBoundingClientRect() : null;
          const closeBtn = el.querySelector('[id$="-close"]');
          const cr = closeBtn ? closeBtn.getBoundingClientRect() : null;
          return {
            role: el.getAttribute('role'),
            ariaLabel: el.getAttribute('aria-label'),
            left: r.left, right: r.right, top: r.top, bottom: r.bottom,
            width: r.width, height: r.height,
            innerW: window.innerWidth, innerH: window.innerHeight,
            scrollW: document.documentElement.scrollWidth,
            hdrHeight: hr ? hr.height : null,
            closeRight: cr ? cr.right : null,
          };
        })()`);
        const reqW = minWidthOverride ?? c.minW;
        assert(m.role === 'dialog', `[${c.name}] ${panelId} missing role=dialog (got ${m.role})`);
        assert(Boolean(m.ariaLabel), `[${c.name}] ${panelId} missing aria-label`);
        assert(m.scrollW <= m.innerW + 2, `[${c.name}] ${panelId} caused horizontal overflow`);
        assert(m.width >= reqW, `[${c.name}] ${panelId} squished! width=${m.width}px < ${reqW}px`);
        assert(m.left >= 0 && m.right <= m.innerW + 2, `[${c.name}] ${panelId} clipped X (${m.left}..${m.right} vs ${m.innerW})`);
        assert(m.top >= 40 && m.bottom <= m.innerH + 2, `[${c.name}] ${panelId} clipped Y (${m.top}..${m.bottom} vs ${m.innerH})`);
        if (m.closeRight !== null) {
          assert(m.closeRight <= m.right + 1 && m.closeRight <= m.innerW, `[${c.name}] ${panelId} close button clipped (${m.closeRight} > ${m.right})`);
        }
        if (m.hdrHeight !== null) {
          assert(m.hdrHeight <= 64, `[${c.name}] ${panelId} header bloated (${m.hdrHeight}px)`);
        }
        if (shotName) await cdp.screenshot(shotName);
        // Verify Escape closes modal cleanly
        await cdp.evalJS(`window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))`);
        await waitFor(`document.getElementById('${panelId}')?.hidden === true`, `${c.name} Escape closes ${panelId}`);
      };

      // 2. Blueprint Schedule
      await checkModal(
        `document.getElementById('btn-bp-schedule')?.click()`,
        'bp-schedule-panel',
        c.name === 'phone_dark' ? 'phone_dark_schedule.png' : null
      );
      // 3. AI Blueprint Mentor
      await checkModal(
        `document.getElementById('btn-bp-mentor')?.click()`,
        'mentor-panel',
        c.name === 'phone_light' ? 'phone_light_mentor.png' : null
      );
      // 4. Campaign Missions
      await checkModal(
        `document.getElementById('btn-campaign-open')?.click()`,
        'campaign-panel'
      );
      // 5. Water Balance Diagram
      await checkModal(
        `document.getElementById('btn-open-wb-diagram')?.click()`,
        'water-diagram-panel'
      );
      // 6. Save / Load Panel
      await checkModal(
        `document.getElementById('btn-save')?.click()`,
        'save-panel',
        null,
        280
      );

      console.log(`   OK ${c.name} (Blueprint bar + 5 modal dialogs + Escape close verified, 0 overlaps/overflows)`);
    }

    assert(errors.length === 0, `Browser/HTTP errors detected:\n${errors.join('\n')}`);
    console.log('\n✅ V54 MOBILE BLUEPRINT & MODAL A11Y E2E AUDIT PASSED!');
  } finally {
    cdp.close();
    killChild(chrome);
    cleanupChromeProfile(userDataDir);
    killChild(server);
  }
}

main().catch((err) => {
  console.error('\n❌ V54 MOBILE BLUEPRINT & MODAL A11Y E2E AUDIT FAILED:\n', err.stack || err.message);
  process.exit(1);
});

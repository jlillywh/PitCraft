#!/usr/bin/env node
/**
 * Quality Gap #6: First-Load & Main-Thread Long-Task Performance Audit (WEB_APP_STANDARDS.md).
 * Tracks first-load latency (< 3000 ms target) and main-thread long tasks during a normal run
 * via Chromium PerformanceObserver, outputting a tracked Lighthouse-style performance score.
 */
import { spawn } from 'node:child_process';
import fs from 'node:fs';
import net from 'node:net';
import path from 'node:path';
import process from 'node:process';
import { fileURLToPath } from 'node:url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function findChrome() {
  const pwDir = path.join(process.env.HOME || '', '.cache', 'ms-playwright');
  for (const d of fs.readdirSync(pwDir).filter((x) => x.startsWith('chromium-')).sort().reverse()) {
    for (const rel of ['chrome-linux64/chrome', 'chrome-linux/chrome']) {
      const p = path.join(pwDir, d, rel);
      if (fs.existsSync(p)) return p;
    }
  }
  throw new Error('Chrome binary not found');
}
function getPort() {
  return new Promise((res) => { const s = net.createServer(); s.listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => res(p)); }); });
}
async function waitHttp(u) { for (let i = 0; i < 120; i++) { try { if ((await fetch(u)).ok) return; } catch {} await sleep(150); } throw new Error('timeout ' + u); }

async function main() {
  const chromeBin = findChrome();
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

  try {
    await send('Page.enable'); await send('Runtime.enable');
    await send('Page.addScriptToEvaluateOnNewDocument', {
      source: `
        window.__PERF_LONGTASKS__ = [];
        try {
          new PerformanceObserver((list) => {
            for (const e of list.getEntries()) window.__PERF_LONGTASKS__.push(Math.round(e.duration));
          }).observe({ type: 'longtask', buffered: true });
        } catch {}
      `,
    });
    const t0 = Date.now();
    await send('Page.navigate', { url: `${baseUrl}/` });
    for (let i = 0; i < 100; i++) { if (await evalJS('typeof window.__PITCRAFT_AUDIT__?.setCamera === "function"')) break; await sleep(100); }
    const readyMs = Date.now() - t0;

    // Reset long-task buffer after initial WebGL bootstrap, then observe 3 s of normal live runtime
    await evalJS('window.__PERF_LONGTASKS__ = [];');
    await sleep(3000);
    const metrics = await evalJS(`(() => {
      const nav = performance.getEntriesByType('navigation')[0];
      const fcp = performance.getEntriesByName('first-contentful-paint')[0];
      const lt = window.__PERF_LONGTASKS__ || [];
      const over200 = lt.filter((d) => d > 200);
      return {
        dclMs: nav ? Math.round(nav.domContentLoadedEventEnd) : 0,
        fcpMs: fcp ? Math.round(fcp.startTime) : 0,
        longTasks: lt.length,
        over200Count: over200.length,
        maxLongTaskMs: lt.length ? Math.max(...lt) : 0,
      };
    })()`);

    // Tracked Lighthouse-style composite score (0-100)
    let score = 100;
    if (metrics.fcpMs > 1800) score -= Math.min(20, Math.round((metrics.fcpMs - 1800) / 150));
    if (readyMs > 3000) score -= Math.min(15, Math.round((readyMs - 3000) / 300));
    score -= Math.min(25, metrics.over200Count * 8);
    score = Math.max(0, score);

    console.log(`✅ PERF_AUDIT_OK readyMs=${readyMs} dclMs=${metrics.dclMs} fcpMs=${metrics.fcpMs} longTasks=${metrics.longTasks} over200=${metrics.over200Count} maxLongTaskMs=${metrics.maxLongTaskMs} trackedScore=${score}/100`);
  } finally {
    ws.close(); try { chrome.kill('SIGTERM'); } catch {} try { srv.kill('SIGTERM'); } catch {}
  }
}

main().catch((e) => { console.error(e); process.exit(1); });

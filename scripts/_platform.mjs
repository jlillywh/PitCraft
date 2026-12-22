/**
 * Cross-platform helpers for PitCraft headless Chromium & Django scripts.
 * Supports Windows (TRADMAN), Linux, and macOS with zero external npm dependencies.
 */
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import process from 'node:process';

export function findPython(root) {
  const envPy = process.env.PITCRAFT_PYTHON;
  if (envPy && fs.existsSync(envPy)) return envPy;

  const candidates = process.platform === 'win32'
    ? [
        path.join(root, '.venv', 'Scripts', 'python.exe'),
        path.join(root, '.venv', 'bin', 'python'),
      ]
    : [
        path.join(root, '.venv', 'bin', 'python'),
        path.join(root, '.venv', 'Scripts', 'python.exe'),
      ];
  for (const cand of candidates) {
    if (fs.existsSync(cand)) return cand;
  }
  return process.platform === 'win32' ? 'python' : 'python3';
}

function playwrightCacheDirs() {
  const dirs = [];
  if (process.env.PLAYWRIGHT_BROWSERS_PATH) dirs.push(process.env.PLAYWRIGHT_BROWSERS_PATH);
  if (process.env.LOCALAPPDATA) dirs.push(path.join(process.env.LOCALAPPDATA, 'ms-playwright'));
  const home = os.homedir();
  if (home) dirs.push(path.join(home, '.cache', 'ms-playwright'));
  if (process.platform !== 'win32') dirs.push('/root/.cache/ms-playwright');
  return [...new Set(dirs.filter(Boolean))];
}

export function findChrome() {
  for (const key of ['PITCRAFT_CHROME', 'CHROME_BIN', 'CHROMIUM_BIN']) {
    const val = process.env[key];
    if (val && fs.existsSync(val)) return val;
  }

  const pwRels = process.platform === 'win32'
    ? ['chrome-win64/chrome.exe', 'chrome-win/chrome.exe']
    : process.platform === 'darwin'
      ? ['chrome-mac/Chromium.app/Contents/MacOS/Chromium', 'chrome-mac-arm64/Chromium.app/Contents/MacOS/Chromium']
      : ['chrome-linux64/chrome', 'chrome-linux/chrome'];

  for (const pwDir of playwrightCacheDirs()) {
    if (!fs.existsSync(pwDir)) continue;
    let entries = [];
    try {
      entries = fs.readdirSync(pwDir).filter((d) => d.startsWith('chromium-')).sort().reverse();
    } catch {
      continue;
    }
    for (const d of entries) {
      for (const rel of pwRels) {
        const p = path.join(pwDir, d, rel);
        if (fs.existsSync(p)) return p;
      }
    }
  }

  const systemCandidates = process.platform === 'win32'
    ? [
        path.join(process.env.PROGRAMFILES || 'C:\\Program Files', 'Google', 'Chrome', 'Application', 'chrome.exe'),
        path.join(process.env['PROGRAMFILES(X86)'] || 'C:\\Program Files (x86)', 'Google', 'Chrome', 'Application', 'chrome.exe'),
        process.env.LOCALAPPDATA ? path.join(process.env.LOCALAPPDATA, 'Google', 'Chrome', 'Application', 'chrome.exe') : null,
        path.join(process.env['PROGRAMFILES(X86)'] || 'C:\\Program Files (x86)', 'Microsoft', 'Edge', 'Application', 'msedge.exe'),
        path.join(process.env.PROGRAMFILES || 'C:\\Program Files', 'Microsoft', 'Edge', 'Application', 'msedge.exe'),
      ]
    : process.platform === 'darwin'
      ? [
          '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
          '/Applications/Chromium.app/Contents/MacOS/Chromium',
        ]
      : [
          '/usr/bin/google-chrome',
          '/usr/bin/chromium',
          '/usr/bin/chromium-browser',
        ];

  for (const cand of systemCandidates) {
    if (cand && fs.existsSync(cand)) return cand;
  }

  throw new Error('Could not find Chrome/Chromium binary. Set PITCRAFT_CHROME to the executable path.');
}

export function findFfmpeg({ optional = false } = {}) {
  for (const key of ['PITCRAFT_FFMPEG', 'FFMPEG_BIN']) {
    const val = process.env[key];
    if (val && fs.existsSync(val)) return val;
  }

  const pwBins = process.platform === 'win32'
    ? ['ffmpeg-win64.exe', 'ffmpeg-win32.exe']
    : process.platform === 'darwin'
      ? ['ffmpeg-mac']
      : ['ffmpeg-linux'];

  for (const pwDir of playwrightCacheDirs()) {
    if (!fs.existsSync(pwDir)) continue;
    let entries = [];
    try {
      entries = fs.readdirSync(pwDir).filter((d) => d.startsWith('ffmpeg-')).sort().reverse();
    } catch {
      continue;
    }
    for (const d of entries) {
      for (const bin of pwBins) {
        const p = path.join(pwDir, d, bin);
        if (fs.existsSync(p)) return p;
      }
    }
  }

  if (process.platform !== 'win32') {
    for (const p of ['/usr/bin/ffmpeg', '/usr/local/bin/ffmpeg']) {
      if (fs.existsSync(p)) return p;
    }
  }

  const probe = spawnSync(process.platform === 'win32' ? 'ffmpeg.exe' : 'ffmpeg', ['-version'], {
    stdio: 'ignore',
    windowsHide: true,
  });
  if (probe.status === 0) return process.platform === 'win32' ? 'ffmpeg.exe' : 'ffmpeg';

  if (optional) return null;
  throw new Error('Could not find ffmpeg binary. Install ffmpeg on PATH or set FFMPEG_BIN.');
}

export function defaultPreviewDir() {
  if (process.env.PITCRAFT_PREVIEW_DIR) return path.resolve(process.env.PITCRAFT_PREVIEW_DIR);
  return path.join(os.tmpdir(), 'pitcraft-previews');
}

export function createChromeProfile(prefix = 'pitcraft-chrome-') {
  return fs.mkdtempSync(path.join(os.tmpdir(), prefix));
}

export function cleanupChromeProfile(dir) {
  if (!dir) return;
  try {
    fs.rmSync(dir, { recursive: true, force: true, maxRetries: 5, retryDelay: 150 });
  } catch {}
}

export function headlessChromeArgs({ port, width = 1440, height = 900, userDataDir, extra = [] }) {
  const useSwiftShader =
    process.platform !== 'win32' ||
    ['1', 'true', 'yes'].includes(String(process.env.PITCRAFT_SWIFTSHADER || '').toLowerCase());
  const args = [
    '--headless=new',
    '--no-sandbox',
    '--disable-gpu-sandbox',
    '--disable-dev-shm-usage',
    '--use-gl=angle',
    ...(useSwiftShader ? ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] : ['--use-angle=d3d11']),
    '--ignore-gpu-blocklist',
    '--no-first-run',
    '--no-default-browser-check',
    `--remote-debugging-port=${port}`,
    `--window-size=${width},${height}`,
  ];
  if (userDataDir) args.push(`--user-data-dir=${userDataDir}`);
  args.push(...extra, 'about:blank');
  return args;
}

export function killChild(proc) {
  if (!proc) return;
  try {
    proc.kill('SIGTERM');
  } catch {}
}

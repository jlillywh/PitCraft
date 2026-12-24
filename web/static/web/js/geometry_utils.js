// Stage V81: Pure geometry, binary decoding & HUD formatting helpers extracted from app.js.

export function decodeFloat32(b64) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return new Float32Array(bytes.buffer);
}

export function decodeUint8(b64) {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
  return bytes;
}

export function angleLerp(a, b, f) {
  const d = Math.atan2(Math.sin(b - a), Math.cos(b - a));
  return a + d * f;
}

export const fmt = (v, d = 0) =>
  Number(v).toLocaleString(undefined, { maximumFractionDigits: d, minimumFractionDigits: d });

export function clock(t) {
  const day = Math.floor(t / 86400) + 1;
  const s = Math.floor(t % 86400);
  const hh = String(Math.floor(s / 3600)).padStart(2, '0');
  const mm = String(Math.floor((s % 3600) / 60)).padStart(2, '0');
  const ss = String(s % 60).padStart(2, '0');
  return `Day ${day} ${hh}:${mm}:${ss}`;
}

export function stateLabel(st) {
  return String(st || '').replace(/_/g, ' ');
}

export function ptToSegmentDist(px, py, ax, ay, bx, by) {
  const dx = bx - ax, dy = by - ay;
  const len2 = dx * dx + dy * dy;
  if (len2 < 1e-9) return Math.hypot(px - ax, py - ay);
  const t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / len2));
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
}

export function ptToPolylineDist(px, py, pts) {
  let best = Infinity;
  for (let i = 0; i < (pts || []).length - 1; i++) {
    const d = ptToSegmentDist(px, py, pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1]);
    if (d < best) best = d;
  }
  return best;
}

// Stage V91: Standalone ES module for PitCraft 3D mining equipment mesh factories & excavator IK.
import * as THREE from 'three';

export const mat = (c, roughness = 0.52, metalness = 0.18) =>
  new THREE.MeshStandardMaterial({ color: c, roughness, metalness });

export const YELLOW = mat(0xf2b632, 0.36, 0.24);
export const DARK = mat(0x282c32, 0.86, 0.12);
export const GREY = mat(0x8894a0, 0.42, 0.35);
export const WASTE_LOAD = mat(0x8a6a4a, 0.95, 0.02);
export const ORE_LOAD = mat(0xe8bd42, 0.78, 0.15);
export const PAF_LOAD = mat(0x8b3fd9, 0.85, 0.08);
export const TOPSOIL_LOAD = mat(0x4b3621, 0.96, 0.02);

export const BEACON_MAT = new THREE.MeshStandardMaterial({
  color: 0xffb300, emissive: 0xff8f00, emissiveIntensity: 1.4, roughness: 0.2, metalness: 0.1,
});
export const HEADLIGHT_MAT = new THREE.MeshStandardMaterial({
  color: 0xfffde7, emissive: 0xfff5c0, emissiveIntensity: 1.2, roughness: 0.15, metalness: 0.1,
});
export const DUST_PUFF_MAT = new THREE.MeshBasicMaterial({
  color: 0xc2b29a, transparent: true, opacity: 0.34, depthWrite: false,
});
BEACON_MAT.userData.shared = true;
HEADLIGHT_MAT.userData.shared = true;
DUST_PUFF_MAT.userData.shared = true;

export const UNIT_BOX_GEO = new THREE.BoxGeometry(1, 1, 1);
UNIT_BOX_GEO.userData.shared = true;

export function addSafetyBeacon(parent, x, y, z) {
  const b = new THREE.Mesh(new THREE.CylinderGeometry(0.24, 0.28, 0.42, 8), BEACON_MAT);
  b.position.set(x, y, z);
  parent.add(b);
  return b;
}

export function box(w, h, d, m, x, y, z) {
  const b = new THREE.Mesh(UNIT_BOX_GEO, m);
  b.scale.set(w, h, d);
  b.position.set(x, y, z);
  b.castShadow = true;
  b.receiveShadow = true;
  return b;
}

export function makeTruckMesh(id, labelPrefix = 'T', labelFn = null) {
  // Built facing +X (the sim's heading 0 = east). About a 90 t rigid hauler with hydraulic tipping bed.
  const g = new THREE.Group();
  g.add(box(9.5, 1.0, 4.6, DARK, 0, 1.6, 0));
  for (const [x, z] of [[3.2, 2.4], [3.2, -2.4], [-2.8, 2.4], [-2.8, -2.4]]) {
    const w = new THREE.Mesh(new THREE.CylinderGeometry(1.4, 1.4, 1.0, 16), DARK);
    w.rotation.x = Math.PI / 2;
    w.position.set(x, 1.4, z);
    w.castShadow = true;
    g.add(w);
  }
  g.add(box(2.4, 2.2, 5.2, YELLOW, 3.4, 3.0, 0));
  g.add(box(1.6, 1.4, 1.8, GREY, 3.6, 4.6, 1.5));
  g.add(box(0.22, 0.42, 0.65, HEADLIGHT_MAT, 4.65, 2.45, -1.65));
  g.add(box(0.22, 0.42, 0.65, HEADLIGHT_MAT, 4.65, 2.45, 1.65));
  addSafetyBeacon(g, 3.6, 5.52, 1.5);

  const dustPuffs = [];
  for (let di = 0; di < 3; di++) {
    const p = new THREE.Mesh(new THREE.SphereGeometry(0.95, 7, 6), DUST_PUFF_MAT.clone());
    p.visible = false;
    g.add(p);
    dustPuffs.push({ mesh: p, offset: di / 3 });
  }

  const bedPivot = new THREE.Group();
  bedPivot.position.set(-4.2, 2.1, 0);
  bedPivot.add(box(6.6, 2.4, 5.4, YELLOW, 2.9, 1.2, 0));
  bedPivot.add(box(1.8, 0.3, 5.2, YELLOW, 6.2, 2.45, 0));
  const load = new THREE.Mesh(new THREE.BoxGeometry(6.0, 1.6, 4.8), WASTE_LOAD);
  load.position.set(2.9, 2.5, 0);
  load.castShadow = true;
  load.receiveShadow = true;
  load.visible = false;
  bedPivot.add(load);
  g.add(bedPivot);

  const cylMat = mat(0xd1d5db);
  const cyls = [];
  for (const cz of [-1.4, 1.4]) {
    const c = new THREE.Mesh(new THREE.CylinderGeometry(0.22, 0.28, 1.0, 8), cylMat);
    c.position.set(0.2, 2.1, cz);
    c.visible = false;
    g.add(c);
    cyls.push(c);
  }

  const dumpStream = new THREE.Group();
  dumpStream.position.set(-4.6, 2.2, 0);
  dumpStream.visible = false;
  const streamChunks = [];
  for (let i = 0; i < 6; i++) {
    const ch = new THREE.Mesh(new THREE.BoxGeometry(0.75, 0.65, 0.75), WASTE_LOAD);
    ch.position.set(-0.3 - (i % 3) * 0.45, -i * 0.35, ((i % 2) - 0.5) * 2.2);
    dumpStream.add(ch);
    streamChunks.push(ch);
  }
  g.add(dumpStream);

  g.userData.load = load;
  g.userData.bedPivot = bedPivot;
  g.userData.cyls = cyls;
  g.userData.dumpStream = dumpStream;
  g.userData.streamChunks = streamChunks;
  g.userData.dustPuffs = dustPuffs;
  g.userData.bedAngle = 0;
  g.userData.dumpPhase = 0;

  if (labelFn) {
    const tag = labelFn(`${labelPrefix}${id}`);
    tag.position.set(0, 8, 0);
    g.add(tag);
  }
  return g;
}

export function makeWaterTruckMesh(labelFn = null) {
  const g = new THREE.Group();
  const whiteMat = mat(0xf1f5f9, 0.32, 0.16);
  const blueStripeMat = mat(0x0284c7, 0.35, 0.22);
  const mistMat = new THREE.MeshBasicMaterial({
    color: 0xe0f2fe, transparent: true, opacity: 0.42, side: THREE.DoubleSide, depthWrite: false,
  });
  g.add(box(8.0, 0.85, 3.8, DARK, 0, 1.35, 0));
  for (const [x, z] of [[2.7, 2.0], [2.7, -2.0], [-2.5, 2.0], [-2.5, -2.0]]) {
    const w = new THREE.Mesh(new THREE.CylinderGeometry(1.15, 1.15, 0.8, 14), DARK);
    w.rotation.x = Math.PI / 2;
    w.position.set(x, 1.15, z);
    w.castShadow = true;
    g.add(w);
  }
  g.add(box(2.1, 2.0, 3.8, whiteMat, 2.8, 2.75, 0));
  g.add(box(1.5, 1.2, 2.6, GREY, 2.8, 4.15, 0));
  g.add(box(0.2, 0.36, 0.55, HEADLIGHT_MAT, 3.9, 2.25, -1.2));
  g.add(box(0.2, 0.36, 0.55, HEADLIGHT_MAT, 3.9, 2.25, 1.2));
  addSafetyBeacon(g, 2.8, 4.95, 0);
  const tank = new THREE.Mesh(new THREE.CylinderGeometry(1.55, 1.55, 5.2, 16), whiteMat);
  tank.rotation.z = Math.PI / 2;
  tank.position.set(-1.1, 3.15, 0);
  tank.castShadow = true;
  g.add(tank);
  const band = new THREE.Mesh(new THREE.CylinderGeometry(1.58, 1.58, 1.1, 16), blueStripeMat);
  band.rotation.z = Math.PI / 2;
  band.position.set(-1.1, 3.15, 0);
  g.add(band);
  g.add(box(0.3, 0.25, 4.6, GREY, -4.1, 1.45, 0));
  const sprayFan = new THREE.Mesh(new THREE.ConeGeometry(4.2, 5.8, 12, 1, true), mistMat);
  sprayFan.rotation.z = -Math.PI / 2.25;
  sprayFan.position.set(-6.8, 0.9, 0);
  sprayFan.visible = false;
  g.add(sprayFan);
  if (labelFn) {
    const tag = labelFn('WT1', 'label label-facility');
    tag.position.set(0, 6.8, 0);
    g.add(tag);
  }
  return { obj: g, sprayFan };
}

export function makeBlastDrillRigMesh(labelFn = null) {
  const g = new THREE.Group();
  const trackMat = mat(0x1f2937, 0.85, 0.15);
  const steelMat = mat(0x64748b, 0.42, 0.55);
  const mastMat = mat(0xd97706, 0.42, 0.30);
  for (const tz of [-1.45, 1.45]) {
    g.add(box(5.0, 0.95, 0.75, trackMat, 0, 0.48, tz));
  }
  g.add(box(4.8, 1.5, 2.5, YELLOW, -0.3, 1.65, 0));
  g.add(box(1.9, 1.6, 2.0, GREY, 1.5, 2.95, 0.4));
  addSafetyBeacon(g, 1.5, 3.95, 0.4);
  g.add(box(0.42, 12.5, 0.42, mastMat, -2.4, 6.8, -0.75));
  g.add(box(0.42, 12.5, 0.42, mastMat, -2.4, 6.8, 0.75));
  g.add(box(0.35, 0.45, 1.9, mastMat, -2.4, 13.0, 0));
  const drillRod = new THREE.Mesh(new THREE.CylinderGeometry(0.16, 0.16, 11.5, 8), steelMat);
  drillRod.position.set(-2.4, 5.8, 0);
  g.add(drillRod);
  const rotaryHead = box(1.0, 1.1, 1.1, YELLOW, -2.4, 9.5, 0);
  g.add(rotaryHead);
  const collarDust = new THREE.Mesh(new THREE.CylinderGeometry(0.95, 1.4, 0.7, 10), DUST_PUFF_MAT.clone());
  collarDust.position.set(-2.4, 0.35, 0);
  collarDust.visible = false;
  g.add(collarDust);
  if (labelFn) {
    const tag = labelFn('DR1', 'label label-facility');
    tag.position.set(0, 14.5, 0);
    g.add(tag);
  }
  return { obj: g, drillRod, rotaryHead, collarDust };
}

export function makeDozer(loadMat) {
  const g = new THREE.Group();
  const trackMat = mat(0x1f2937);
  const steelMat = mat(0x475569);
  for (const tz of [-1.8, 1.8]) {
    g.add(box(5.4, 1.1, 0.9, trackMat, 0, 0.55, tz));
    g.add(box(4.8, 0.45, 0.7, YELLOW, 0, 1.15, tz));
  }
  g.add(box(4.6, 1.4, 2.8, YELLOW, -0.1, 1.6, 0));
  g.add(box(2.2, 1.5, 2.2, GREY, -0.7, 2.95, 0));
  g.add(box(2.3, 0.25, 2.3, YELLOW, -0.7, 3.8, 0));
  addSafetyBeacon(g, -0.7, 4.12, 0);
  const stack = new THREE.Mesh(new THREE.CylinderGeometry(0.14, 0.14, 1.6, 8), trackMat);
  stack.position.set(1.2, 3.0, 0.6);
  g.add(stack);
  g.add(box(0.8, 1.3, 0.45, steelMat, -2.8, 0.9, 0));

  const bladePivot = new THREE.Group();
  bladePivot.position.set(0.8, 1.0, 0);
  bladePivot.add(box(2.4, 0.3, 0.3, YELLOW, 1.2, 0.0, -2.1));
  bladePivot.add(box(2.4, 0.3, 0.3, YELLOW, 1.2, 0.0, 2.1));
  bladePivot.add(box(0.55, 2.1, 5.4, YELLOW, 2.6, 0.45, 0));
  bladePivot.add(box(0.35, 0.35, 5.5, steelMat, 2.85, -0.45, 0));
  const wedge = new THREE.Mesh(new THREE.ConeGeometry(2.1, 1.7, 8), loadMat || WASTE_LOAD);
  wedge.scale.set(0.75, 1.0, 1.8);
  wedge.position.set(3.7, 0.05, 0);
  wedge.visible = false;
  bladePivot.add(wedge);
  g.add(bladePivot);

  return { obj: g, bladePivot, wedge };
}

export function makeWheelLoader(loadMat = ORE_LOAD) {
  const g = new THREE.Group();
  const tyreMat = mat(0x1e242b);
  const rimMat = mat(0xf2b632);
  const steelMat = mat(0x475569);
  g.add(box(7.2, 1.1, 3.0, YELLOW, -0.4, 1.7, 0));
  for (const [wx, wz] of [[2.1, 1.9], [2.1, -1.9], [-2.5, 1.9], [-2.5, -1.9]]) {
    const tyre = new THREE.Mesh(new THREE.CylinderGeometry(1.45, 1.45, 0.95, 16), tyreMat);
    tyre.rotation.x = Math.PI / 2;
    tyre.position.set(wx, 1.45, wz);
    g.add(tyre);
    const rim = new THREE.Mesh(new THREE.CylinderGeometry(0.68, 0.68, 1.0, 12), rimMat);
    rim.rotation.x = Math.PI / 2;
    rim.position.set(wx, 1.45, wz);
    g.add(rim);
  }
  g.add(box(3.4, 2.0, 3.1, YELLOW, -2.3, 3.0, 0));
  g.add(box(2.0, 1.7, 2.2, GREY, 0.3, 3.5, 0));
  g.add(box(2.1, 0.25, 2.3, YELLOW, 0.3, 4.45, 0));
  addSafetyBeacon(g, 0.3, 4.78, 0);

  const boomPivot = new THREE.Group();
  boomPivot.position.set(1.2, 2.6, 0);
  boomPivot.add(box(4.6, 0.48, 0.38, YELLOW, 2.3, 0, -1.25));
  boomPivot.add(box(4.6, 0.48, 0.38, YELLOW, 2.3, 0, 1.25));
  boomPivot.add(box(0.55, 0.55, 2.6, steelMat, 2.4, 0, 0));

  const bucketPivot = new THREE.Group();
  bucketPivot.position.set(4.6, 0, 0);
  bucketPivot.add(box(2.2, 0.32, 4.2, steelMat, 1.1, -0.75, 0));
  bucketPivot.add(box(0.32, 1.9, 4.2, steelMat, 0.1, 0.05, 0));
  bucketPivot.add(box(2.1, 1.6, 0.28, steelMat, 1.0, 0.0, -2.0));
  bucketPivot.add(box(2.1, 1.6, 0.28, steelMat, 1.0, 0.0, 2.0));
  const bucketLoad = new THREE.Mesh(new THREE.BoxGeometry(1.8, 1.15, 3.6), loadMat);
  bucketLoad.position.set(1.1, 0.05, 0);
  bucketLoad.visible = false;
  bucketPivot.add(bucketLoad);
  boomPivot.add(bucketPivot);
  g.add(boomPivot);

  const pourStream = new THREE.Group();
  pourStream.visible = false;
  const pourChunks = [];
  for (let i = 0; i < 6; i++) {
    const ch = new THREE.Mesh(new THREE.BoxGeometry(0.6, 0.55, 0.6), loadMat);
    ch.position.set((i % 2 - 0.5) * 0.5, -i * 0.4, ((i % 3) - 1) * 1.0);
    pourStream.add(ch);
    pourChunks.push(ch);
  }
  g.add(pourStream);

  return { obj: g, boomPivot, bucketPivot, bucketLoad, pourStream, pourChunks };
}

export const EX_SHOULDER_R = 1.8;
export const EX_SHOULDER_Y = 3.4;
export const EX_BOOM_LEN = 7.2;
export const EX_STICK_LEN = 5.4;

export function solveExcavatorIK(rTarget, yTarget) {
  const dx = rTarget - EX_SHOULDER_R;
  const dy = yTarget - EX_SHOULDER_Y;
  const minD = Math.abs(EX_BOOM_LEN - EX_STICK_LEN) + 0.3;
  const maxD = EX_BOOM_LEN + EX_STICK_LEN - 0.15;
  const dist = Math.min(maxD, Math.max(minD, Math.hypot(dx, dy)));
  const baseAngle = Math.atan2(dy, dx);
  const cosAlpha = Math.min(1, Math.max(-1,
    (EX_BOOM_LEN * EX_BOOM_LEN + dist * dist - EX_STICK_LEN * EX_STICK_LEN) / (2 * EX_BOOM_LEN * dist)));
  const cosBeta = Math.min(1, Math.max(-1,
    (EX_BOOM_LEN * EX_BOOM_LEN + EX_STICK_LEN * EX_STICK_LEN - dist * dist) / (2 * EX_BOOM_LEN * EX_STICK_LEN)));
  const boomAngle = baseAngle + Math.acos(cosAlpha);
  const stickAngle = -(Math.PI - Math.acos(cosBeta));
  return { boomAngle, stickAngle };
}

export function makeExcavatorMesh(id = 1, labelFn = null) {
  const g = new THREE.Group();
  g.add(box(7.0, 1.4, 1.6, DARK, 0, 0.7, 2.4));
  g.add(box(7.0, 1.4, 1.6, DARK, 0, 0.7, -2.4));
  g.add(box(5.0, 0.8, 3.2, GREY, 0, 1.6, 0));

  const upper = new THREE.Group();
  upper.position.y = 2.0;
  upper.add(box(6.4, 2.6, 4.6, YELLOW, -0.9, 1.3, 0));
  upper.add(box(1.4, 2.2, 4.4, DARK, -3.9, 1.2, 0));
  upper.add(box(2.2, 2.1, 1.8, GREY, 1.2, 3.2, 1.4));
  addSafetyBeacon(upper, 1.2, 4.46, 1.4);

  const boomPivot = new THREE.Group();
  boomPivot.position.set(EX_SHOULDER_R, EX_SHOULDER_Y - 2.0, 0);
  boomPivot.add(box(EX_BOOM_LEN, 1.1, 1.1, YELLOW, EX_BOOM_LEN * 0.5, 0, 0));
  boomPivot.add(box(3.4, 0.45, 0.45, GREY, 2.0, 0.75, 0));

  const stickPivot = new THREE.Group();
  stickPivot.position.set(EX_BOOM_LEN, 0, 0);
  stickPivot.add(box(EX_STICK_LEN, 0.85, 0.85, YELLOW, EX_STICK_LEN * 0.5, 0, 0));

  const bucketPivot = new THREE.Group();
  bucketPivot.position.set(EX_STICK_LEN, 0, 0);
  bucketPivot.add(box(2.0, 0.32, 2.5, DARK, 1.0, -0.95, 0));
  bucketPivot.add(box(0.32, 1.7, 2.5, DARK, 0.15, -0.15, 0));
  bucketPivot.add(box(1.8, 1.4, 0.25, DARK, 0.9, -0.25, 1.15));
  bucketPivot.add(box(1.8, 1.4, 0.25, DARK, 0.9, -0.25, -1.15));
  const bucketLoad = box(1.5, 1.1, 2.0, WASTE_LOAD, 1.0, -0.2, 0);
  bucketLoad.visible = false;
  bucketPivot.add(bucketLoad);

  const dumpStream = new THREE.Group();
  const streamChunks = [];
  for (let i = 0; i < 4; i++) {
    const ch = new THREE.Mesh(new THREE.BoxGeometry(0.65, 0.65, 0.75), WASTE_LOAD);
    ch.position.set((i % 2 ? 0.35 : -0.35), -i * 0.65, (i < 2 ? 0.35 : -0.35));
    dumpStream.add(ch);
    streamChunks.push(ch);
  }
  dumpStream.visible = false;
  g.add(dumpStream);

  stickPivot.add(bucketPivot);
  boomPivot.add(stickPivot);
  upper.add(boomPivot);
  g.add(upper);

  g.userData.upper = upper;
  g.userData.boomPivot = boomPivot;
  g.userData.stickPivot = stickPivot;
  g.userData.bucketPivot = bucketPivot;
  g.userData.bucketLoad = bucketLoad;
  g.userData.dumpStream = dumpStream;
  g.userData.streamChunks = streamChunks;
  g.userData.animPhase = 0;
  g.userData.lastSimTime = null;

  const rest = solveExcavatorIK(8.5, 4.5);
  boomPivot.rotation.z = rest.boomAngle;
  stickPivot.rotation.z = rest.stickAngle;
  bucketPivot.rotation.z = -0.3;

  if (labelFn) {
    const tag = labelFn(`EX${id}`);
    tag.position.set(0, 10.5, 0);
    g.add(tag);
  }
  return g;
}

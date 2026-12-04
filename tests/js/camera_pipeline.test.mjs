import test from 'node:test'; import assert from 'node:assert/strict'; import fs from 'node:fs'; import path from 'node:path';
import { ROOT, mod, mediapipe, installModel, fakeDom } from './helpers.mjs';
const pts = JSON.parse(fs.readFileSync(path.join(ROOT, 'tests/fixtures/hands.json'), 'utf8'));   // real dataset landmark dots per letter

const toLm = (p) => p.map(([x, y]) => ({ x: x / 300, y: y / 300, z: 0 }));
// hand-skeleton in MediaPipe order for the "two open hands" rule (synthetic)
const openHand = (dx = 0) => { const lm = Array.from({ length: 21 }, () => ({ x: .5 + dx, y: .9, z: 0 })); const cols = [.36, .44, .52, .6];
  [[5, 6, 7, 8], [9, 10, 11, 12], [13, 14, 15, 16], [17, 18, 19, 20]].forEach((f, i) => { const x = cols[i] + dx; lm[f[0]] = { x, y: .62, z: 0 }; lm[f[1]] = { x, y: .52, z: 0 }; lm[f[2]] = { x, y: .44, z: 0 }; lm[f[3]] = { x, y: .37, z: 0 }; });
  lm[1] = { x: .4 + dx, y: .82, z: 0 }; lm[2] = { x: .33 + dx, y: .74, z: 0 }; lm[3] = { x: .28 + dx, y: .68, z: 0 }; lm[4] = { x: .22 + dx, y: .62, z: 0 }; return lm; };

async function boot() {
  const env = fakeDom(); installModel(); mediapipe.frames = [];
  const { createCamera } = await mod('camera'); const accepted = []; const states = [];
  const cam = createCamera({ stage: env.mk('stage'), onAccept: s => accepted.push(s.id), onState: st => states.push(st) });
  await cam.start();
  const step = (frame, ms = 33) => { env.clock.t += ms; env.video.currentTime += ms / 1000; mediapipe.frames.push(frame); env.raf.cb(); };
  return { env, cam, accepted, states, step };
}
const hand = (lm) => ({ landmarks: [lm] });

test('REGRESSION: landmarker must be configured for two hands (S = two raised hands)', async () => {
  await boot(); assert.equal(mediapipe.options.numHands, 2);
});
test('a held letter is accepted exactly once, then needs a release to repeat', async () => {
  const { accepted, step } = await boot(); const lm = toLm(pts.A);
  for (let i = 0; i < 60; i++) step(hand(lm));          // ~2 s of the same letter
  assert.deepEqual(accepted, ['a']);
  for (let i = 0; i < 60; i++) step(hand(lm));          // keep holding: no repeat
  assert.deepEqual(accepted, ['a']);
  for (let i = 0; i < 20; i++) step({ landmarks: [] }); // hand leaves ~0.66 s -> released
  for (let i = 0; i < 60; i++) step(hand(lm));
  assert.deepEqual(accepted, ['a', 'a']);
});
test('changing letter resets the hold timer; a brief flash of another letter is not accepted', async () => {
  const { accepted, step } = await boot();
  for (let i = 0; i < 25; i++) step(hand(toLm(pts.B)));   // 0.8 s of B
  for (let i = 0; i < 25; i++) step(hand(toLm(pts.C)));   // switch to C before B reached 1.5 s
  assert.deepEqual(accepted, []);
  for (let i = 0; i < 40; i++) step(hand(toLm(pts.C)));
  assert.deepEqual(accepted, ['c']);
});
test('no-hand frames never produce a sign and do not throw', async () => {
  const { accepted, step, states } = await boot();
  for (let i = 0; i < 120; i++) step({ landmarks: [] });
  assert.deepEqual(accepted, []); assert.equal(states.at(-1).tracking, false);
});
test('two open hands are accepted as S (rule), one open hand is not', async () => {
  const a = await boot(); for (let i = 0; i < 60; i++) a.step({ landmarks: [openHand(-.2), openHand(.2)] });
  assert.deepEqual(a.accepted, ['s']);
  const b = await boot(); for (let i = 0; i < 80; i++) b.step({ landmarks: [openHand(0)] });
  assert.ok(!b.accepted.includes('s'));
});
test('random garbage landmarks are rejected by the confidence/margin/entropy gate', async () => {
  const { accepted, step } = await boot(); let seed = 7; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
  for (let i = 0; i < 150; i++) step(hand(Array.from({ length: 21 }, () => ({ x: rnd(), y: rnd(), z: 0 }))));
  assert.deepEqual(accepted, []);
});
test('stop() releases the camera tracks and shows the placeholder again', async () => {
  const { cam, env, step } = await boot(); step({ landmarks: [] }); cam.stop();
  assert.equal(env.stream.stopped, 1); assert.equal(cam.running, false);
});
test('pagehide (tab closed / navigated away) releases the webcam', async () => {
  const { env, step } = await boot(); step({ landmarks: [] });
  (env.listeners.pagehide || []).forEach(f => f()); assert.ok(env.stream.stopped >= 1);
});
test('start() twice does not open a second camera stream', async () => {
  const { env, cam } = await boot(); let opened = 0; const orig = navigator.mediaDevices.getUserMedia;
  Object.defineProperty(globalThis, 'navigator', { value: { mediaDevices: { getUserMedia: async (...a) => { opened++; return orig(...a); } } }, configurable: true });
  await cam.start(); assert.equal(opened, 0);
});
test('S survives the second hand being dropped for a few frames (hands touching / flicker)', async () => {
  const { accepted, step } = await boot();
  for (let i = 0; i < 90; i++) step({ landmarks: i % 4 === 3 ? [openHand(-.2)] : [openHand(-.2), openHand(.2)] });   // every 4th frame only one hand (~130 ms gaps)
  assert.deepEqual(accepted, ['s']);
});
test('S still works when MediaPipe reports the second hand with lower confidence (0.35)', async () => {
  const { accepted, step } = await boot();
  for (let i = 0; i < 70; i++) step({ landmarks: [openHand(-.2), openHand(.2)], handedness: [[{ score: .95 }], [{ score: .35 }]] });
  assert.deepEqual(accepted, ['s']);
});
test('S is not triggered by one open hand plus a fist, nor by two fists', async () => {
  const fist = (dx) => { const h = openHand(dx); [8, 12, 16, 20].forEach(t => { h[t] = { x: h[t].x, y: .66, z: 0 }; }); [7, 11, 15, 19].forEach(t => { h[t] = { x: h[t].x, y: .58, z: 0 }; }); return h; };
  const a = await boot(); for (let i = 0; i < 80; i++) a.step({ landmarks: [openHand(-.2), fist(.2)] }); assert.ok(!a.accepted.includes('s'));
  const b = await boot(); for (let i = 0; i < 80; i++) b.step({ landmarks: [fist(-.2), fist(.2)] }); assert.ok(!b.accepted.includes('s'));
});
test('detector is configured permissively enough to keep the second hand', async () => {
  await boot(); assert.equal(mediapipe.options.numHands, 2); assert.ok(mediapipe.options.minHandDetectionConfidence <= 0.4 && mediapipe.options.minTrackingConfidence <= 0.4);
});

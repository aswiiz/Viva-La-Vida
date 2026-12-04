import test from 'node:test'; import assert from 'node:assert/strict';
import { mod } from './helpers.mjs';
const { drawHand, FINGER_COLORS, fingerOf, colorOf, isTip } = await mod('overlay');
// MediaPipe HAND_CONNECTIONS (21 landmarks, 21 connections)
const CONN = [[0, 1], [1, 2], [2, 3], [3, 4], [0, 5], [5, 6], [6, 7], [7, 8], [5, 9], [9, 10], [10, 11], [11, 12], [9, 13], [13, 14], [14, 15], [15, 16], [13, 17], [0, 17], [17, 18], [18, 19], [19, 20]].map(([start, end]) => ({ start, end }));
const hand = Array.from({ length: 21 }, (_, i) => ({ x: (i + 1) / 22, y: ((i * 7) % 21 + 1) / 22, z: 0 }));
const recorder = () => { const log = { arcs: [], lines: [], fills: [], strokes: [] }, st = { fillStyle: '', strokeStyle: '' };
  const ctx = { save() {}, restore() {}, beginPath() {}, ctx: st, set fillStyle(v) { st.fillStyle = v; }, get fillStyle() { return st.fillStyle; }, set strokeStyle(v) { st.strokeStyle = v; }, get strokeStyle() { return st.strokeStyle; },
    moveTo(x, y) { log.from = [x, y]; }, lineTo(x, y) { log.to = [x, y]; }, stroke() { if (log.to) { log.lines.push({ from: log.from, to: log.to, color: st.strokeStyle }); log.to = null; } },
    arc(x, y, r) { log.arcs.push({ x, y, r }); }, fill() { log.fills.push(st.fillStyle); } }; return { ctx, log }; };

test('one colour per finger, white wrist, six distinct colours', () => {
  assert.equal(new Set(Object.values(FINGER_COLORS)).size, 6);
  assert.deepEqual([0, 1, 4, 5, 8, 9, 12, 13, 16, 17, 20].map(fingerOf), ['wrist', 'thumb', 'thumb', 'index', 'index', 'middle', 'middle', 'ring', 'ring', 'pinky', 'pinky']);
  assert.deepEqual([1, 2, 3, 4, 5, 8, 12, 16, 20].filter(isTip), [4, 8, 12, 16, 20]);
});
test('draws all 21 landmarks at the exact MediaPipe positions (x*W, y*H) with the finger colour', () => {
  const { ctx, log } = recorder(); drawHand(ctx, hand, CONN, 640, 480, 1);
  assert.equal(log.arcs.length, 21); assert.equal(log.fills.length, 21);
  hand.forEach((p, i) => { assert.ok(Math.abs(log.arcs[i].x - p.x * 640) < 1e-9 && Math.abs(log.arcs[i].y - p.y * 480) < 1e-9, `landmark ${i}`); assert.equal(log.fills[i], colorOf(i)); });
  assert.ok(log.arcs[8].r > log.arcs[7].r, 'fingertips are drawn larger');
});
test('draws all 21 connections, coloured by finger (palm links neutral)', () => {
  const { ctx, log } = recorder(); drawHand(ctx, hand, CONN, 640, 480, 1); assert.equal(log.lines.length, 21);
  const byPair = Object.fromEntries(CONN.map((c, i) => [`${c.start}-${c.end}`, log.lines[i].color]));
  assert.equal(byPair['5-6'], FINGER_COLORS.index); assert.equal(byPair['9-10'], FINGER_COLORS.middle); assert.equal(byPair['0-1'], FINGER_COLORS.thumb); assert.equal(byPair['17-18'], FINGER_COLORS.pinky); assert.equal(byPair['5-9'], '#E5E7EB');
});
test('two hands draw 42 landmarks; sizes scale with the canvas', () => {
  const { ctx, log } = recorder(); drawHand(ctx, hand, CONN, 640, 480, 1); drawHand(ctx, hand, CONN, 1280, 960, 2); assert.equal(log.arcs.length, 42); assert.ok(Math.abs(log.arcs[21 + 8].r - 2 * log.arcs[8].r) < 1e-9);
});
test('incomplete or missing landmarks never throw', () => {
  const { ctx, log } = recorder(); drawHand(ctx, null, CONN, 640, 480); drawHand(ctx, hand.slice(0, 5), CONN, 640, 480); drawHand(ctx, hand, undefined, 640, 480); assert.equal(log.arcs.length, 21);
});

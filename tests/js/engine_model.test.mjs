import test from 'node:test'; import assert from 'node:assert/strict'; import fs from 'node:fs'; import path from 'node:path';
import { ROOT, mod, installModel, fakeDom } from './helpers.mjs';
const pts = JSON.parse(fs.readFileSync(path.join(ROOT, 'tests/fixtures/hands.json'), 'utf8'));
const lm = p => p.map(([x, y]) => ({ x: x / 300, y: y / 300, z: 0 }));
fakeDom(); const data = installModel(); const { mlp } = await mod('model'); const { features, N_FEATURES } = await mod('features'); const { GestureEngine } = await mod('engine'); await mlp.load('/m.json');
const LETTERS = Object.keys(pts).filter(L => !'SDMNPTX'.includes(L));   // M, P, T are custom gestures now (fixtures hold the old ASL shapes); S is a rule   // letters the model knows (M/P/T fixtures are dataset ASL shapes: see the custom-gesture test below)

test('model JSON: 26 classes = 22 letters + M/P/T + NONE (S is rule-based), layer sizes chain, finite weights, gate present', () => {
  assert.equal(data.labels.length, 26); assert.ok(!data.labels.includes('S')); assert.ok(data.labels.includes('NONE'));
  const dims = data.W.map(W => [W.length, W[0].length]); assert.equal(dims[0][0], 267); assert.equal(data.features, N_FEATURES); assert.equal(data.mean.length, 267);
  dims.forEach((d, i) => { if (i) assert.equal(d[0], dims[i - 1][1]); assert.equal(data.b[i].length, d[1]); }); assert.equal(dims.at(-1)[1], 26);
  assert.ok(data.W.flat(2).every(Number.isFinite) && data.b.flat().every(Number.isFinite));
  assert.ok(data.gate && data.gate.min_p >= 0.5 && data.gate.min_p <= 0.9 && data.gate.max_entropy <= 0.6);
});
test('every letter handshape from the dataset is read back as itself through the browser pipeline', () => {
  const bad = LETTERS.filter(L => { const r = mlp.predict(lm(pts[L]), 300, 300); return !(r && r.ok && r.label === L.toLowerCase()); });
  assert.deepEqual(bad, [], 'letters not recognised: ' + bad.join(','));
});
test('mirrored (other-hand) input is still recognised for most letters', () => {
  const ok = LETTERS.filter(L => { const r = mlp.predict(lm(pts[L].map(([x, y]) => [300 - x, y])), 300, 300); return r && r.label === L.toLowerCase(); }).length;
  assert.ok(ok / LETTERS.length >= 0.8, `only ${ok}/${LETTERS.length}`);
});
test('invalid inputs never raise; false acceptance of degenerate clouds stays low (SYNTHETIC, not real-world)', () => {
  let seed = 3; const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647; const acc = [0, 0, 0, 0], per = 75;
  for (let i = 0; i < per * 4; i++) {
    const kind = i % 4, p = Array.from({ length: 21 }, (_, k) => kind === 0 ? { x: rnd(), y: rnd() } : kind === 1 ? { x: .5 + rnd() * .01, y: .5 + rnd() * .01 } : kind === 2 ? { x: k / 20, y: .5 } : { x: rnd(), y: rnd() ** 3 });
    const r = mlp.predict(p, 640, 480); assert.ok(r && Number.isFinite(r.p) && Number.isFinite(r.entropy)); if (r.ok) acc[kind]++;
  }
  console.log(`# false acceptance per frame (noise, collapsed, line, skewed): ${acc.map(a => (a / per * 100).toFixed(0) + '%').join(', ')}  (the engine additionally needs 6/10 agreeing frames held 1.5 s)`);
  assert.ok(acc.reduce((a, b) => a + b, 0) / (per * 4) <= 0.30, 'degenerate-input false acceptance regressed');
});
test('degenerate landmarks (all identical) give finite features and a finite prediction', () => {
  const same = Array.from({ length: 21 }, () => [10, 10]); const out = features(same); assert.equal(out.length, 267); assert.ok(out.every(Number.isFinite));
  const r = mlp.predict(same.map(([x, y]) => ({ x: x / 640, y: y / 480 })), 640, 480); assert.ok(r && Number.isFinite(r.p));
});
test('softmax outputs are a probability distribution, margin and entropy are consistent', () => {
  const r = mlp.predict(lm(pts.A), 300, 300); const sum = r.probs.reduce((a, b) => a + b, 0);
  assert.ok(Math.abs(sum - 1) < 1e-5); assert.ok(r.margin >= 0 && r.margin <= 1 && r.entropy >= 0 && r.entropy <= 1);
});
test('inference latency (Node proxy, NOT a Chromebook measurement)', () => {
  const h = lm(pts.B); for (let i = 0; i < 20; i++) mlp.predict(h, 640, 480); const t = process.hrtime.bigint(); const N = 200;
  for (let i = 0; i < N; i++) mlp.predict(h, 640, 480); const ms = Number(process.hrtime.bigint() - t) / 1e6 / N;
  console.log(`# predict(): ${ms.toFixed(2)} ms/frame in Node`); assert.ok(ms < 15, `too slow: ${ms} ms`);
});
// ---- temporal behaviour of the engine (letters are static handshapes; there is no J/Z trajectory tracking) ----
const run = (eng, frames, hz = 30) => { const out = []; let t = eng._t || 0; for (const f of frames) { t += 1000 / hz; eng._t = t; out.push(eng.update(t, { hands: f ? [{ lm: f }] : [], W: 300, H: 300 })); } return out; };
test('hold timing: not accepted at 1.2 s, accepted after 1.5 s', () => {
  const e = new GestureEngine(); const r = run(e, Array(36).fill(lm(pts.A))); assert.equal(r.filter(s => s.accepted).length, 0);
  const r2 = run(e, Array(20).fill(lm(pts.A))); assert.equal(r2.filter(s => s.accepted).length, 1);
});
test('1-2 noisy frames in the middle of a hold do not reset it (vote window)', () => {
  const e = new GestureEngine(); const frames = Array(60).fill(lm(pts.A)); frames[20] = null; frames[21] = lm(pts.B); const r = run(e, frames);
  assert.equal(r.filter(s => s.accepted).length, 1);
});
test('reset() clears history, timer and the repeat block', () => {
  const e = new GestureEngine(); run(e, Array(60).fill(lm(pts.A))); e.reset(); const r = run(e, Array(60).fill(lm(pts.A))); assert.equal(r.filter(s => s.accepted).length, 1);
});
test('sequence A -> B -> C with releases gives exactly three signs in order', () => {
  const e = new GestureEngine(); const acc = []; for (const L of ['A', 'B', 'C']) { run(e, Array(60).fill(lm(pts[L]))).forEach(s => s.accepted && acc.push(s.accepted)); run(e, Array(15).fill(null)); }
  assert.deepEqual(acc, ['a', 'b', 'c']);
});
test('direct switch A -> B without a release works and does not double-fire A', () => {
  const e = new GestureEngine(); const acc = []; [...Array(60).fill(lm(pts.A)), ...Array(60).fill(lm(pts.B))].forEach(f => run(e, [f]).forEach(s => s.accepted && acc.push(s.accepted)));
  assert.deepEqual(acc, ['a', 'b']);
});
test('no memory growth over 20 000 frames of engine + model work (logic-level leak check, not a browser measurement)', { skip: typeof globalThis.gc !== 'function' && 'run with node --expose-gc' }, () => {
  const e = new GestureEngine(); const h = lm(pts.C);
  for (let i = 0; i < 2000; i++) run(e, [h]); globalThis.gc(); const before = process.memoryUsage().heapUsed;
  for (let i = 0; i < 20000; i++) run(e, [i % 50 < 40 ? h : null]); globalThis.gc(); const grown = (process.memoryUsage().heapUsed - before) / 1e6;
  console.log(`# heap growth after 20k frames: ${grown.toFixed(2)} MB`); assert.ok(grown < 8, `heap grew ${grown} MB`);
});
test('PARITY: browser features() and MLP forward pass match the Python implementation (60 transformed real hands)', () => {
  const fx = JSON.parse(fs.readFileSync(path.join(ROOT, 'tests/fixtures/parity.json'), 'utf8')); let maxF = 0, maxP = 0, agree = 0;
  for (const c of fx.cases) {
    const f = features(c.lm.map(([x, y]) => [x * c.W, y * c.H])); c.feat.forEach((v, i) => { maxF = Math.max(maxF, Math.abs(v - f[i])); });
    const r = mlp.predict(c.lm.map(([x, y]) => ({ x, y })), c.W, c.H); c.probs.forEach((v, i) => { maxP = Math.max(maxP, Math.abs(v - r.probs[i])); });
    if (c.probs.indexOf(Math.max(...c.probs)) === r.probs.indexOf(Math.max(...r.probs))) agree++;
  }
  console.log(`# parity: max |feature diff| ${maxF.toExponential(2)}, max |prob diff| ${maxP.toExponential(2)}, same top-1 ${agree}/${fx.cases.length}`);
  assert.ok(maxF < 1e-6, 'features differ'); assert.ok(maxP < 1e-3, 'probabilities differ'); assert.equal(agree, fx.cases.length);
});
test('Google agreement can only relax the gate for the label our model already chose', () => {
  const h = lm(pts.A); const base = mlp.predict(h, 300, 300), same = mlp.predict(h, 300, 300, 'a'), other = mlp.predict(h, 300, 300, 'b');
  assert.equal(same.label, base.label); assert.equal(other.label, base.label); assert.equal(other.agree, false); assert.equal(same.agree, true);
  assert.ok(!base.ok || same.ok);
});
test('custom gestures D, M, N, P, T, X are model classes', () => { for (const L of ['D', 'M', 'N', 'P', 'T', 'X']) assert.ok(mlp.labels.includes(L), L); });

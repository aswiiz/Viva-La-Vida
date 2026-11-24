// On-device fine-tuning of the gesture MLP (pure JavaScript, no libraries, nothing leaves the browser).
// Starts from the shipped network (trained on simulated hands) and adapts it to REAL landmark recordings,
// while a small replay set of simulated samples keeps the "none" class and unrecorded signs from drifting.
// Feature layout (84 numbers, x at even indices) matches model.js; recorded samples are one hand, so mirroring = negate every x.
// Weight layout matches model.js: layer.W[j * in + i], j = output unit.

// Mirroring a hand (negate every x) gives the other hand. Signs that depend on screen direction change class.
export const MIRROR = { one_l: 'one_r', one_r: 'one_l', fist_l: 'none', left_hand: 'none', none: null, both_palm: null };
export function mirrorVec(v) { const o = new Float32Array(v.length); for (let i = 0; i < v.length; i++) o[i] = i % 2 === 0 ? -v[i] : v[i]; return o; }

export function cloneNet(net) {
  return { classes: [...net.classes], input: net.input, activation: 'relu',
    layers: net.layers.map(L => ({ in: L.in, out: L.out, W: Float32Array.from(L.W), b: Float32Array.from(L.b) })) };
}
export function netToJSON(net) {
  return { classes: net.classes, input: net.input, activation: 'relu',
    layers: net.layers.map(L => ({ in: L.in, out: L.out, W: Array.from(L.W, x => +x.toFixed(5)), b: Array.from(L.b, x => +x.toFixed(5)) })) };
}
function forward(net, v, keep) {
  let h = v; const acts = [h];
  net.layers.forEach((L, li) => {
    const o = new Float32Array(L.out), last = li === net.layers.length - 1;
    for (let j = 0; j < L.out; j++) { let s = L.b[j]; const base = j * L.in; for (let i = 0; i < L.in; i++) s += L.W[base + i] * h[i]; o[j] = last ? s : (s > 0 ? s : 0); }
    h = o; if (keep) acts.push(h);
  });
  if (keep) return acts;
  return h;
}
export function probs(net, v) {
  const z = forward(net, v, false); let mx = -Infinity; for (const x of z) if (x > mx) mx = x;
  let s = 0; const e = Array.from(z, x => { const t = Math.exp(x - mx); s += t; return t; });
  return e.map(x => x / s);
}
export function predictIndex(net, v) { const p = probs(net, v); let k = 0; for (let i = 1; i < p.length; i++) if (p[i] > p[k]) k = i; return k; }
export function accuracy(net, samples) {
  if (!samples.length) return null;
  let ok = 0; for (const s of samples) if (predictIndex(net, s.v) === s.y) ok++;
  return ok / samples.length;
}

const tick = () => new Promise(r => setTimeout(r, 0));
// samples: [{ v: Float32Array(40), y: classIndex, w: weight }]
export async function fineTune(net0, samples, { epochs = 30, lr = 5e-4, batch = 64, l2 = 1e-4, onProgress } = {}) {
  const net = cloneNet(net0), L = net.layers;
  const m = L.map(l => ({ W: new Float32Array(l.W.length), b: new Float32Array(l.b.length) })), v2 = L.map(l => ({ W: new Float32Array(l.W.length), b: new Float32Array(l.b.length) }));
  const g = L.map(l => ({ W: new Float32Array(l.W.length), b: new Float32Array(l.b.length) }));
  const order = Array.from(samples.keys()); let step = 0;
  for (let ep = 0; ep < epochs; ep++) {
    for (let i = order.length - 1; i > 0; i--) { const j = (Math.random() * (i + 1)) | 0; [order[i], order[j]] = [order[j], order[i]]; }
    let loss = 0;
    for (let b0 = 0; b0 < order.length; b0 += batch) {
      const idx = order.slice(b0, b0 + batch); let wsum = 0;
      g.forEach(x => { x.W.fill(0); x.b.fill(0); });
      for (const k of idx) {
        const s = samples[k], acts = forward(net, s.v, true), z = acts[acts.length - 1];
        let mx = -Infinity; for (const x of z) if (x > mx) mx = x;
        let sum = 0; const p = Array.from(z, x => { const t = Math.exp(x - mx); sum += t; return t; }).map(t => t / sum);
        loss += -Math.log(p[s.y] + 1e-9) * s.w; wsum += s.w;
        let d = new Float32Array(z.length); for (let c = 0; c < z.length; c++) d[c] = (p[c] - (c === s.y ? 1 : 0)) * s.w;
        for (let li = L.length - 1; li >= 0; li--) {
          const l = L[li], a = acts[li], nd = li > 0 ? new Float32Array(l.in) : null;
          for (let j = 0; j < l.out; j++) {
            const dj = d[j]; if (dj === 0) continue; g[li].b[j] += dj; const base = j * l.in;
            for (let i = 0; i < l.in; i++) { g[li].W[base + i] += dj * a[i]; if (nd) nd[i] += dj * l.W[base + i]; }
          }
          if (nd) { for (let i = 0; i < nd.length; i++) if (acts[li][i] <= 0) nd[i] = 0; d = nd; }   // ReLU gradient
        }
      }
      step++; const b1 = 0.9, b2 = 0.999, c1 = 1 - Math.pow(b1, step), c2 = 1 - Math.pow(b2, step);
      L.forEach((l, li) => {
        for (const key of ['W', 'b']) {
          const P = l[key], G = g[li][key], M = m[li][key], V = v2[li][key];
          for (let i = 0; i < P.length; i++) {
            const gr = G[i] / wsum + (key === 'W' ? l2 * P[i] : 0);
            M[i] = b1 * M[i] + (1 - b1) * gr; V[i] = b2 * V[i] + (1 - b2) * gr * gr;
            P[i] -= lr * (M[i] / c1) / (Math.sqrt(V[i] / c2) + 1e-8);
          }
        }
      });
    }
    onProgress?.(ep + 1, epochs, loss / samples.reduce((a, s) => a + s.w, 0));
    await tick();
  }
  return net;
}

// ---- build the training set from recorded samples (+ simulated replay) ----
// recorded: [{ label, v:[40], take }]  -> hold out the LAST take of every sign that has >= 2 takes (frames inside one take are near-duplicates)
export function splitTakes(recorded, takeSize = 40) {
  const seen = {}, per = {};
  const withTake = recorded.map(r => { const k = r.label; per[k] = (per[k] || 0) + 1; return { ...r, take: r.take ?? `${k}#${Math.floor((per[k] - 1) / takeSize)}` }; });
  const takesOf = {}; withTake.forEach(r => { (takesOf[r.label] = takesOf[r.label] || []); if (!takesOf[r.label].includes(r.take)) takesOf[r.label].push(r.take); });
  const heldTake = {}; for (const [lab, ts] of Object.entries(takesOf)) if (ts.length >= 2) heldTake[lab] = ts[ts.length - 1];
  return { train: withTake.filter(r => heldTake[r.label] !== r.take), val: withTake.filter(r => heldTake[r.label] === r.take) };
}
export function toSamples(recorded, classes, { weight = 3, mirror = true } = {}) {
  const idx = Object.fromEntries(classes.map((c, i) => [c, i])), out = [];
  for (const r of recorded) {
    if (!(r.label in idx)) continue;
    const v = Float32Array.from(r.v); out.push({ v, y: idx[r.label], w: weight });
    if (mirror) { const ml = r.label in MIRROR ? MIRROR[r.label] : r.label; if (ml && ml in idx) out.push({ v: mirrorVec(v), y: idx[ml], w: weight * 0.6 }); }
  }
  return out;
}
export function replaySamples(replay) { return replay.X.map((x, i) => ({ v: Float32Array.from(x), y: replay.y[i], w: 1 })); }

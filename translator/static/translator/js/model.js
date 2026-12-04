// Sign model v2: a small MLP (267-256-128-26 incl. a NONE class) on ORDERED MediaPipe landmarks, trained by ml/train_landmarks.py, run locally in the browser.
// Features (js/features.js == ml/features.py): normalised coordinates, all 210 joint distances, 15 finger-joint flexion cosines. Landmarks are converted to
// isotropic pixel units (x*W, y*H) first, so the camera's aspect ratio never squashes the hand.
import { features, N_FEATURES } from './features.js';

export const mlp = {
  ready: false, net: null, labels: [], mean: null, std: null, cvAccuracy: null, gate: { min_p: 0.6, min_margin: 0.3, max_entropy: 0.5 },
  async load(url) {
    if (this.ready || !url) return this.ready;
    try {
      const d = await (await fetch(url)).json();
      if (d.features !== N_FEATURES) throw new Error(`model expects ${d.features} features, browser computes ${N_FEATURES}`);
      this.labels = d.labels; this.cvAccuracy = d.cv_accuracy; if (d.gate) this.gate = d.gate;
      this.mean = Float64Array.from(d.mean); this.std = Float64Array.from(d.std);
      this.net = d.W.map((W, l) => ({ in: W.length, out: W[0].length, W: Float32Array.from(W.flat()), b: Float32Array.from(d.b[l]) }));
      this.ready = true;
    } catch (e) { console.error('letter model not loaded', e); }
    return this.ready;
  },
  // hint: lower-case label that an independent classifier (Google's GestureRecognizer) proposed. It can only RELAX the gate for a frame whose own top-1 equals
  // the hint; it never changes which label wins.
  predict(lm, W, H, hint = null) {
    if (!this.ready) return null;
    const f = features(lm.map(p => [p.x * W, p.y * H]));
    let h = new Float32Array(N_FEATURES); for (let i = 0; i < N_FEATURES; i++) h[i] = (f[i] - this.mean[i]) / this.std[i];
    this.net.forEach((L, li) => {
      const o = Float32Array.from(L.b);
      for (let i = 0; i < L.in; i++) { const v = h[i]; if (v === 0) continue; const base = i * L.out; for (let j = 0; j < L.out; j++) o[j] += v * L.W[base + j]; }
      if (li < this.net.length - 1) for (let j = 0; j < L.out; j++) if (o[j] < 0) o[j] = 0;
      h = o;
    });
    const mx = Math.max(...h); let sum = 0; const e = Array.from(h, x => { const v = Math.exp(x - mx); sum += v; return v; });
    const pr = e.map(v => v / sum); let k = 0; for (let i = 1; i < pr.length; i++) if (pr[i] > pr[k]) k = i;
    let second = 0; for (let i = 0; i < pr.length; i++) if (i !== k && pr[i] > second) second = pr[i];
    const entropy = -pr.reduce((a, v) => a + (v > 0 ? v * Math.log(v) : 0), 0) / Math.log(pr.length), margin = pr[k] - second;
    const label = this.labels[k].toLowerCase(), agree = !!hint && hint === label, g = this.gate;
    const mp = agree ? g.min_p * 0.8 : g.min_p, mm = agree ? g.min_margin * 0.6 : g.min_margin, me = agree ? Math.min(0.8, g.max_entropy * 1.2) : g.max_entropy;
    return { label, p: pr[k], margin, entropy, probs: pr, agree, ok: this.labels[k] !== 'NONE' && pr[k] >= mp && margin >= mm && entropy <= me };
  }
};

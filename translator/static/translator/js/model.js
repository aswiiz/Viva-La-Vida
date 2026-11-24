// Trained gesture model (small MLP, 84 landmark numbers -> 18 single-hand signs + "both_palm" + "none"), run locally in the browser.
// Trained by ml/train_viva19.py on the Viva-La-Vida 19-sign dataset (ml/data/viva_19) + simulated hands + augmentation.
// Feature vector (same as ml/viva19.py features84): hand 1 = right-most hand on screen, hand 2 = the other one; every point is
// relative to hand 1's wrist and divided by hand 1's palm size; a missing hand is zeros. Depth (z) is not used.
// Coordinates are pixels of the MIRRORED frame (x*W, y*H) so the aspect ratio is right.
const PALM = [5, 9, 13, 17];
export function vectorOf(lm, W, H, lm2) {
  const hands = [lm, lm2].filter(Boolean).map(h => h.map(p => [p.x * W, p.y * H])).sort((a, b) => b[0][0] - a[0][0]);
  const v = new Float32Array(84), w = hands[0][0];
  const size = PALM.reduce((s, i) => s + Math.hypot(hands[0][i][0] - w[0], hands[0][i][1] - w[1]), 0) / PALM.length || 1e-6;
  hands.forEach((h, k) => { for (let i = 0; i < 21; i++) { v[k * 42 + i * 2] = (h[i][0] - w[0]) / size; v[k * 42 + i * 2 + 1] = (h[i][1] - w[1]) / size; } });
  return v;
}

const KEY = 'vlv_user_model';   // model trained on this device from real recordings (see /collect/)
const compatible = (a, b) => a && b && a.classes?.join() === b.classes?.join() && a.layers?.length === b.layers?.length
  && a.layers.every((L, i) => L.in === b.layers[i].in && L.out === b.layers[i].out && L.W?.length === b.layers[i].W.length && L.b?.length === b.layers[i].b.length);
function deviceModel(base) { try { const d = JSON.parse(localStorage.getItem(KEY)); return compatible(d, base) ? d : null; } catch { return null; } }

export const mlp = {
  ready: false, net: null, base: null, source: 'none',
  async load(url) {
    if (this.ready || !url || new URLSearchParams(location.search).has('nomodel')) return this.ready;   // ?nomodel=1 = rules (+Google) only
    try {
      this.base = await (await fetch(url)).json();
      const dev = deviceModel(this.base);
      this.setNet(dev || this.base, dev ? 'device' : 'default');
    } catch (e) { console.warn('gesture model not loaded, using rules only', e); }
    return this.ready;
  },
  setNet(net, source = 'default') { this.net = net; this.ready = true; this.source = source; },
  saveDevice(net, info) { try { localStorage.setItem(KEY, JSON.stringify({ ...net, info })); } catch { return false; } this.setNet(net, 'device'); return true; },
  deviceInfo() { try { return JSON.parse(localStorage.getItem(KEY))?.info || null; } catch { return null; } },
  clearDevice() { try { localStorage.removeItem(KEY); } catch {} if (this.base) this.setNet(this.base, 'default'); },
  predict(lm, W, H) {
    if (!this.ready) return null;
    let h = vectorOf(lm, W, H);
    this.net.layers.forEach((L, li) => {
      const o = new Float32Array(L.out);
      for (let j = 0; j < L.out; j++) { let s = L.b[j]; const base = j * L.in; for (let i = 0; i < L.in; i++) s += L.W[base + i] * h[i]; o[j] = (li < this.net.layers.length - 1) ? Math.max(0, s) : s; }
      h = o;
    });
    const bi = this.net.classes.indexOf('both_palm'); if (bi >= 0) h[bi] = -Infinity;   // one hand can never be the two-hand sign
    const mx = Math.max(...h); let sum = 0; const e = Array.from(h, x => { const v = Math.exp(x - mx); sum += v; return v; });
    let k = 0; for (let i = 1; i < e.length; i++) if (e[i] > e[k]) k = i;
    return { label: this.net.classes[k], p: e[k] / sum };
  }
};

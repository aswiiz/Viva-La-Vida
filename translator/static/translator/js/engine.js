// Turns per-frame letter predictions into one accepted sign: confident prediction -> 6 of the last 10 frames agree -> held HOLD ms
// -> accepted once; the same letter needs a release (or another letter) before it can repeat.
import { mlp } from './model.js';
const HOLD = 1500, VOTES = 6, WINDOW = 10, RELEASE = 400;
// S = two raised hands (🙌): a rule, not a model class. A finger counts as extended when its tip is clearly farther from the wrist than its knuckle (rotation invariant,
// tolerant of foreshortening); a hand is "open" with at least 3 of the 4 fingers extended; any two open hands make S.
const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
export const fingersExtended = lm => [[8, 5], [12, 9], [16, 13], [20, 17]].filter(([tip, mcp]) => dist(lm[tip], lm[0]) > dist(lm[mcp], lm[0]) * 1.3).length;
export const isOpenHand = lm => fingersExtended(lm) >= 3;
export const twoHandsUp = hands => hands.filter(h => isOpenHand(h.lm)).length >= 2;
// Google's GestureRecognizer labels that coincide with one of our signs. Used ONLY as agreement evidence (relaxes the gate when our own model already picked the same label).
export const GOOGLE_HINT = { Thumb_Up: 'm', ILoveYou: 't', Victory: 'v' };
const GRACE = 400;   // MediaPipe often loses the second hand for a few frames when the hands touch: keep S alive this long (ms)
const area = lm => { const xs = lm.map(p => p.x), ys = lm.map(p => p.y); return (Math.max(...xs) - Math.min(...xs)) * (Math.max(...ys) - Math.min(...ys)); };

export class GestureEngine {
  constructor() { this.reset(); }
  reset() { this.hist = []; this.stable = null; this.since = 0; this.blockedLabel = null; this.lastSeen = 0; this.lastTwo = -1e9; }
  update(now, { hands, W, H }) {
    const st = { tracking: hands.length > 0, stable: null, share: 0, progress: 0, blocked: false, remain: 0, accepted: null, src: null, dbg: [] };
    let label = null, p = 0;
    st.dbg.push(`hands: ${hands.length}${hands.length ? ' (open: ' + hands.filter(h => isOpenHand(h.lm)).length + ')' : ''}`);
    const two = twoHandsUp(hands); if (two) this.lastTwo = now;
    const keep = !two && now - this.lastTwo < GRACE && hands.length >= 1 && hands.some(h => isOpenHand(h.lm));     // second hand dropped for a moment
    if (two || keep) { label = 's'; p = 0.99; st.src = { rule: 'two hands' }; st.dbg.push(keep ? 'two open hands (bridging a dropped frame) -> S' : 'two open hands -> S'); }
    else if (hands.length) {
      const sure = hands.filter(h => h.score === undefined || h.score >= 0.5), pool = sure.length ? sure : hands;
      const hand = pool.reduce((a, b) => (area(b.lm) > area(a.lm) ? b : a));     // the clearly larger / nearer hand wins
      const hint = hand.g && hand.g.score >= 0.6 && !(globalThis.location && /nogoogle=1/.test(globalThis.location.search || '')) ? GOOGLE_HINT[hand.g.categoryName] || null : null;
      const r = mlp.predict(hand.lm, W, H, hint);
      if (r) { p = r.p; if (r.ok) label = r.label; st.src = { mlp: r.label, p: r.p }; st.dbg.push(`model ${r.label.toUpperCase()} ${(r.p * 100) | 0}%  margin ${r.margin.toFixed(2)}  entropy ${r.entropy.toFixed(2)}${r.agree ? '  +Google agrees' : ''}${r.ok ? '' : '  (rejected)'}`); }
    }
    this.hist.push(label); if (this.hist.length > WINDOW) this.hist.shift();
    const counts = {}; this.hist.forEach(l => { if (l) counts[l] = (counts[l] || 0) + 1; });
    const top = Object.entries(counts).sort((a, b) => b[1] - a[1])[0];
    const cand = top && top[1] >= VOTES ? top[0] : null;
    st.share = top ? top[1] / WINDOW : 0;
    if (cand) this.lastSeen = now;
    if (cand !== this.stable) { this.stable = cand; this.since = now; }
    if (!cand && this.blockedLabel && now - this.lastSeen > RELEASE) this.blockedLabel = null;   // released
    if (cand && cand !== this.blockedLabel && this.blockedLabel && cand !== this.blockedLabel) this.blockedLabel = null;   // changed letter
    st.stable = cand;
    if (cand) {
      if (cand === this.blockedLabel) st.blocked = true;
      else {
        const held = now - this.since; st.progress = Math.min(1, held / HOLD); st.remain = Math.max(0, HOLD - held);
        if (held >= HOLD) { st.accepted = cand; this.blockedLabel = cand; }
      }
    }
    return st;
  }
}

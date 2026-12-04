// Draws the 21 Google AI Edge MediaPipe hand landmarks exactly where MediaPipe reports them (normalised x/y * canvas size), one colour per finger.
// Landmark ids: 0 wrist | 1-4 thumb | 5-8 index | 9-12 middle | 13-16 ring | 17-20 pinky (tips: 4, 8, 12, 16, 20).
export const FINGER_COLORS = { wrist: '#FFFFFF', thumb: '#FF9F0A', index: '#30D158', middle: '#0A84FF', ring: '#BF5AF2', pinky: '#FF375F' };
export const PALM_COLOR = '#E5E7EB';
export const fingerOf = i => i === 0 ? 'wrist' : i <= 4 ? 'thumb' : i <= 8 ? 'index' : i <= 12 ? 'middle' : i <= 16 ? 'ring' : 'pinky';
export const isTip = i => i > 0 && i % 4 === 0;
export const colorOf = i => FINGER_COLORS[fingerOf(i)];
const connectionColor = (a, b) => { const fa = fingerOf(a), fb = fingerOf(b); return fa === fb ? FINGER_COLORS[fa] : a === 0 ? FINGER_COLORS[fb] : PALM_COLOR; };

/** Draw one hand. `connections` is HandLandmarker.HAND_CONNECTIONS ({start, end} pairs); `u` scales line/dot sizes (canvas width / 640). */
export function drawHand(ctx, lm, connections, W, H, u = 1) {
  if (!lm || lm.length < 21) return;
  ctx.save(); ctx.lineCap = 'round'; ctx.lineJoin = 'round';
  ctx.lineWidth = 4 * u; ctx.globalAlpha = 0.9;
  for (const c of connections || []) {
    const a = lm[c.start], b = lm[c.end]; if (!a || !b) continue;
    ctx.strokeStyle = connectionColor(c.start, c.end); ctx.beginPath(); ctx.moveTo(a.x * W, a.y * H); ctx.lineTo(b.x * W, b.y * H); ctx.stroke();
  }
  ctx.globalAlpha = 1; ctx.lineWidth = 1.5 * u; ctx.strokeStyle = '#FFFFFF';
  for (let i = 0; i < 21; i++) {
    const p = lm[i]; if (!p) continue;
    ctx.fillStyle = colorOf(i); ctx.beginPath(); ctx.arc(p.x * W, p.y * H, (i === 0 ? 7 : isTip(i) ? 6.5 : 4.5) * u, 0, Math.PI * 2); ctx.fill(); ctx.stroke();
  }
  ctx.restore();
}

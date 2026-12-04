// Landmark features for the sign model. Identical to ml/features.py (a parity test compares the two number-for-number).
// Input: 21 ordered MediaPipe landmarks as ISOTROPIC coordinates: x * videoWidth, y * videoHeight (never the raw 0..1 values - that would squash
// the hand by the camera's aspect ratio). Translation- and scale-invariant; rotation is kept on purpose.
//   42 centred + RMS-normalised coordinates | 210 pairwise distances | 15 finger-joint flexion cosines  = 267
export const N_FEATURES = 42 + 210 + 15;
export const FINGERS = { thumb: [1, 2, 3, 4], index: [5, 6, 7, 8], middle: [9, 10, 11, 12], ring: [13, 14, 15, 16], pinky: [17, 18, 19, 20] };
const PAIRS = []; for (let i = 0; i < 21; i++) for (let j = i + 1; j < 21; j++) PAIRS.push([i, j]);
const JOINTS = [[0, 1, 2], [1, 2, 3], [2, 3, 4], [0, 5, 6], [5, 6, 7], [6, 7, 8], [0, 9, 10], [9, 10, 11], [10, 11, 12],
  [0, 13, 14], [13, 14, 15], [14, 15, 16], [0, 17, 18], [17, 18, 19], [18, 19, 20]];

export function normalise(pts) {                    // pts: [[x, y] * 21]
  let cx = 0, cy = 0; for (const [x, y] of pts) { cx += x; cy += y; } cx /= 21; cy /= 21;
  let ss = 0; for (const [x, y] of pts) ss += (x - cx) ** 2 + (y - cy) ** 2;
  const s = Math.max(Math.sqrt(ss / 21), 1e-6);
  return pts.map(([x, y]) => [(x - cx) / s, (y - cy) / s]);
}

export function features(pts) {                     // -> Float64Array(267)
  const Q = normalise(pts), out = new Float64Array(N_FEATURES); let k = 0;
  for (const [x, y] of Q) { out[k++] = x; out[k++] = y; }
  for (const [i, j] of PAIRS) out[k++] = Math.hypot(Q[i][0] - Q[j][0], Q[i][1] - Q[j][1]);
  for (const [a, b, c] of JOINTS) {
    const ux = Q[a][0] - Q[b][0], uy = Q[a][1] - Q[b][1], vx = Q[c][0] - Q[b][0], vy = Q[c][1] - Q[b][1];
    out[k++] = (ux * vx + uy * vy) / Math.max(Math.hypot(ux, uy) * Math.hypot(vx, vy), 1e-9);
  }
  return out;
}

// Rotation-invariant finger state helpers (same maths as ml/features.finger_extension): tip-to-wrist over knuckle-to-wrist distance.
// > ~1.45 clearly extended, < ~1.10 curled. Thumb: tip-to-index-knuckle over palm width.
const d = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
export function fingerExtension(pts) {
  const out = {};
  for (const name of ['index', 'middle', 'ring', 'pinky']) { const [mcp, , , tip] = FINGERS[name]; out[name] = d(pts[tip], pts[0]) / Math.max(d(pts[mcp], pts[0]), 1e-6); }
  out.thumb = d(pts[4], pts[5]) / Math.max(d(pts[5], pts[17]), 1e-6);
  return out;
}

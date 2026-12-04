"""Landmark features for the sign model. MUST stay identical to translator/static/translator/js/features.js (a parity test compares them).

Input: 21 ordered MediaPipe landmarks as isotropic 2-D coordinates (browser: x*videoWidth, y*videoHeight - never the raw 0..1 values, which would
squash the hand by the camera's aspect ratio). Translation- and scale-invariant; rotation is deliberately KEPT (G/H, I/J, P/K/Q differ by orientation).
  42  centred + RMS-normalised coordinates
 210  all pairwise landmark distances (same normalisation)   <- tells "thumb tip touches index tip", "fist" vs "open hand", ... independent of rotation
  15  cosine of the flexion angle at each finger joint       <- how curled each finger is
= 267 features
"""
import numpy as np

N_FEATURES = 42 + 210 + 15
PAIRS = [(i, j) for i in range(21) for j in range(i + 1, 21)]
JOINTS = [(0, 1, 2), (1, 2, 3), (2, 3, 4), (0, 5, 6), (5, 6, 7), (6, 7, 8), (0, 9, 10), (9, 10, 11), (10, 11, 12),
          (0, 13, 14), (13, 14, 15), (14, 15, 16), (0, 17, 18), (17, 18, 19), (18, 19, 20)]
_I = np.array([p[0] for p in PAIRS]); _J = np.array([p[1] for p in PAIRS])
_A = np.array([j[0] for j in JOINTS]); _B = np.array([j[1] for j in JOINTS]); _C = np.array([j[2] for j in JOINTS])

def normalise(P):
    P = np.asarray(P, float); Q = P - P.mean(0)
    s = max(float(np.sqrt((Q ** 2).sum(1).mean())), 1e-6)
    return Q / s

def features(P):
    """P: (21, 2) -> (267,) float64.   Also accepts (N, 21, 2) -> (N, 267)."""
    P = np.asarray(P, float)
    if P.ndim == 3: return np.stack([features(p) for p in P])
    Q = normalise(P)
    d = np.sqrt(((Q[_I] - Q[_J]) ** 2).sum(1))
    u = Q[_A] - Q[_B]; v = Q[_C] - Q[_B]
    cos = (u * v).sum(1) / np.maximum(np.sqrt((u ** 2).sum(1)) * np.sqrt((v ** 2).sum(1)), 1e-9)
    return np.concatenate([Q.ravel(), d, cos])

# ---- finger state helpers (used by the M/P/T pose synthesiser and the tests) ----
FINGERS = {"thumb": [1, 2, 3, 4], "index": [5, 6, 7, 8], "middle": [9, 10, 11, 12], "ring": [13, 14, 15, 16], "pinky": [17, 18, 19, 20]}

def finger_extension(P):
    """Per-finger straightness/extension in [0..]: tip-to-wrist distance over knuckle-to-wrist distance (index..pinky), thumb: tip-to-index-knuckle over palm width.
    Rotation invariant. > ~1.3 (fingers) means clearly extended; < ~1.05 means curled."""
    P = np.asarray(P, float); w = P[0]
    out = {}
    for name in ("index", "middle", "ring", "pinky"):
        mcp, _, _, tip = FINGERS[name]
        out[name] = float(np.hypot(*(P[tip] - w)) / max(np.hypot(*(P[mcp] - w)), 1e-6))
    out["thumb"] = float(np.hypot(*(P[4] - P[5])) / max(np.hypot(*(P[5] - P[17])), 1e-6))
    return out

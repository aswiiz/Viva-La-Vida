"""Shared feature code for the 19-sign dataset model (Python side; mirrored by static/translator/js/signmodel.js).

Input  : hands = list of (21, 2) arrays of landmark x,y in IMAGE pixels of the MIRRORED (selfie) frame, y pointing down.
Output : 84 numbers = [hand1 (21x2), hand2 (21x2)], hand1 = right-most hand on screen, hand2 = the other one.
         Everything is relative to the hand-1 wrist and divided by hand-1's palm size, so position / distance / camera
         resolution do not matter. A missing hand is zeros. Depth (z) is not used: the dataset's z is synthetic and tiny.
"""
import numpy as np

SIGN_TO_ID = {
    'Fist': 'fist', 'Left-facing fist': 'fist_l', 'Thumbs up': 'thumb_up', 'Thumbs down': 'thumb_dn',
    'Index up': 'one_up', 'Index down': 'one_dn', 'Point left': 'one_l', 'Point right': 'one_r',
    'Two fingers (V)': 'victory', 'Crossed fingers': 'cross', 'I love you': 'love', 'Rock sign': 'horns',
    'Call me': 'call', 'Three fingers': 'three', 'Four fingers': 'four', 'Raised hand': 'palm',
    'Vulcan salute': 'vulcan', 'Leftwards hand': 'left_hand', 'Raising hands (2 hands)': 'both_palm'}
PALM_IDX = (5, 9, 13, 17)


def palm_size(h):
    return float(np.mean(np.linalg.norm(h[list(PALM_IDX)] - h[0], axis=1))) + 1e-6


def features84(hands):
    """hands: list of (21,2) arrays (max 2 used)."""
    hs = sorted([np.asarray(h, np.float64)[:, :2] for h in hands][:2], key=lambda h: -h[0, 0])   # right-most wrist first
    if not hs:
        return np.zeros(84, np.float32)
    s, w = palm_size(hs[0]), hs[0][0]
    out = np.zeros((2, 21, 2))
    for i, h in enumerate(hs):
        out[i] = (h - w) / s
    return out.reshape(-1).astype(np.float32)


def from_dataset_row(row126):
    """Dataset row (h1 xyz*21, h2 xyz*21) -> the same 84 features (re-normalised by palm size)."""
    a = np.asarray(row126, np.float64).reshape(2, 21, 3)[:, :, :2]
    if not np.any(a[1]):
        a = a[:1]
    else:
        a = a + 0.0
    # dataset hand 2 is already expressed relative to hand 1's wrist, so shift it back before reusing features84
    hands = [a[0]] + ([a[1]] if len(a) > 1 else [])
    s = palm_size(hands[0])
    out = np.zeros((2, 21, 2))
    for i, h in enumerate(hands):
        out[i] = h / s
    return out.reshape(-1).astype(np.float32)


CHAINS = ((1, 2, 3, 4), (5, 6, 7, 8), (9, 10, 11, 12), (13, 14, 15, 16), (17, 18, 19, 20))


def augment(x84, rng, rot=10.0, noise=0.03, bend=12.0, aniso=0.08):
    """Realistic variation on a normalised sample: global tilt, per-finger bend, jitter, aspect-ratio change."""
    P = x84.reshape(2, 21, 2).copy().astype(np.float64)
    present = [np.any(P[i]) for i in range(2)]
    for i in range(2):
        if not present[i]:
            continue
        base = P[i][0].copy()
        for ch in CHAINS:
            a = np.deg2rad(rng.normal(0, bend / 2)); c, s = np.cos(a), np.sin(a)
            piv = P[i][ch[0]].copy()
            for k in ch[1:]:
                d = P[i][k] - piv; P[i][k] = piv + np.array([c * d[0] - s * d[1], s * d[0] + c * d[1]])
    th = np.deg2rad(np.clip(rng.normal(0, rot / 2), -rot * 1.5, rot * 1.5)); c, s = np.cos(th), np.sin(th)
    R = np.array([[c, -s], [s, c]]); P = P @ R.T
    P[..., 0] *= 1 + rng.uniform(-aniso, aniso); P[..., 1] *= 1 + rng.uniform(-aniso, aniso)
    for i in range(2):
        if present[i]:
            P[i] += rng.normal(0, noise, P[i].shape)
    for i in range(2):
        if not present[i]:
            P[i] = 0
    return P.reshape(-1).astype(np.float32)

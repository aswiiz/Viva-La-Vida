"""Synthesise the three custom gestures from REAL recovered skeletons instead of 3-4 screenshots of one user.

  M = thumbs up         (thumb out, four fingers curled, fist turned sideways: fingers point left/right)
  P = rock / horns      (index + pinky extended, middle + ring curled, thumb tucked, hand upright)
  T = I-love-you        (thumb + index + pinky extended, middle + ring curled, hand upright)

Each finger chain is taken from a different real hand whose finger is in the required state (extended / curled / thumb out / thumb tucked),
re-attached to a base palm by a similarity transform that maps the donor's wrist->knuckle axis onto the base's. So bone lengths, knuckle spacing and
curl shapes are all real (many different hands / sessions), only their combination is new. Global orientation, mirror, jitter come from train_landmarks.augment.
"""
import numpy as np
from features import FINGERS, finger_extension

EXT_HI, EXT_LO = 1.45, 1.10          # index..pinky: tip/knuckle distance from the wrist  (> HI extended, < LO curled)  - measured on the dataset, see report
TH_OUT, TH_IN = 0.90, 0.55           # thumb: tip-to-index-knuckle / palm width           (> OUT sticking out, < IN tucked against the palm)

STATES = {
    "D": dict(index="ext", middle="ext", ring="curl", pinky="curl", thumb="out", rot=(0, 25)),
    "M": dict(index="curl", middle="curl", ring="curl", pinky="curl", thumb="out", rot=(90, 30)),      # fingers point sideways: rotate the upright hand by +-90 deg
    "N": dict(index="curl", middle="curl", ring="curl", pinky="curl", thumb="out", rot=(0, 25)),
    "P": dict(index="ext", middle="curl", ring="curl", pinky="ext", thumb="in", rot=(0, 25)),
    "T": dict(index="ext", middle="curl", ring="curl", pinky="ext", thumb="out", rot=(0, 25)),
    "X": dict(index="ext", middle="ext", ring="ext", pinky="ext", thumb="out", rot=(0, 25)),
}

def _rot(a):
    c, s = np.cos(a), np.sin(a); return np.array([[c, -s], [s, c]])

def pool_by_state(X):
    """Index every real skeleton by the state of each finger -> {finger: {state: [skeleton indices]}}."""
    pool = {f: {"ext": [], "curl": [], "out": [], "in": []} for f in FINGERS}
    for i, P in enumerate(X):
        e = finger_extension(P)
        for f in ("index", "middle", "ring", "pinky"):
            if e[f] > EXT_HI: pool[f]["ext"].append(i)
            elif e[f] < EXT_LO: pool[f]["curl"].append(i)
        if e["thumb"] > TH_OUT: pool["thumb"]["out"].append(i)
        elif e["thumb"] < TH_IN: pool["thumb"]["in"].append(i)
    return pool

def _attach(base, donor, chain, anchor):
    """Move donor's finger chain onto the base palm: similarity transform mapping donor (wrist -> anchor) onto base (wrist -> anchor)."""
    bv = base[anchor] - base[0]; dv = donor[anchor] - donor[0]
    s = np.hypot(*bv) / max(np.hypot(*dv), 1e-6); a = np.arctan2(bv[1], bv[0]) - np.arctan2(dv[1], dv[0])
    M = _rot(a) * s
    return base[0] + (donor[chain] - donor[0]) @ M.T

def synth(gesture, X, pool, rng):
    """One synthetic pose (21, 2) of `gesture` ('M','P','T'), already rotated to its typical orientation (mirror/jitter are added later)."""
    st = STATES[gesture]; base = X[rng.integers(len(X))].copy(); P = base.copy()
    for f, chain in FINGERS.items():
        cand = pool[f][st[f]]
        if not cand: raise ValueError(f"no donor hand for {f}={st[f]}")
        d = X[cand[rng.integers(len(cand))]]
        P[chain] = _attach(base, d, chain, chain[0])         # chain[0] (knuckle / thumb base) lands exactly on the base palm's own joint
    centre, spread = st["rot"]
    ang = np.deg2rad(centre + rng.uniform(-spread, spread)) * (1 if centre == 0 or rng.random() < .5 else -1)
    return (P - P.mean(0)) @ _rot(ang).T

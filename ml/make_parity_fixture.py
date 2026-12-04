"""Writes tests/fixtures/hands.json and parity.json from the exported model (letters_lm.json) and the REAL held-out test hands of viva_landmark_dataset.npz.
  hands.json : one real held-out hand per letter (never trained on, read correctly by the exported model), placed in a 300x300 frame: a pipeline regression
               fixture, NOT an accuracy number (accuracy is in report_viva.txt).
  parity.json: 60 randomly transformed real hands with the Python-computed features and class probabilities, so js/features.js + js/model.js can be compared
               number-for-number.     python ml/make_parity_fixture.py"""
import json, sys
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parent.parent; sys.path.insert(0, str(ROOT / "ml"))
from features import features, N_FEATURES

model = json.load(open(ROOT / "translator/static/translator/model/letters_lm.json"))
W = [np.array(w, np.float64) for w in model["W"]]; b = [np.array(x, np.float64) for x in model["b"]]; mu = np.array(model["mean"]); sd = np.array(model["std"]); labels = model["labels"]
def forward(f):
    h = (f - mu) / sd
    for i, (w, bb) in enumerate(zip(W, b)):
        h = h @ w + bb
        if i < len(W) - 1: h = np.maximum(h, 0)
    e = np.exp(h - h.max()); return e / e.sum()
g = model["gate"]
def accepted(p):
    s = np.sort(p); ent = -(p * np.log(p + 1e-12)).sum() / np.log(len(p)); k = int(p.argmax())
    return labels[k] != "NONE" and s[-1] >= g["min_p"] and s[-1] - s[-2] >= g["min_margin"] and ent <= g["max_entropy"]

d = np.load(ROOT / "ml/data/viva_landmark_dataset.npz", allow_pickle=True); names = [n.upper() for n in d["class_names"]]
X = d["X_test"].reshape(-1, 21, 3)[:, :, :2].astype(float); y = [names[i] for i in d["y_test"]]
hands = {}
for P, L in zip(X, y):
    if L in hands or L not in labels or L in ("D", "M", "N", "P", "T", "X", "NONE"): continue
    p = forward(features(P))
    if labels[int(p.argmax())] == L and accepted(p): hands[L] = (150 + 120 * P).round(2).tolist()      # wrist-relative, |coord| <= 1  ->  inside a 300x300 frame
json.dump(hands, open(ROOT / "tests/fixtures/hands.json", "w")); print("hands.json letters:", "".join(sorted(hands)), len(hands))

rng = np.random.default_rng(42); cases = []; keys = list(hands)
for i in range(60):
    pts = np.array(hands[keys[i % len(keys)]]) + rng.normal(0, 2, (21, 2)); pts = pts @ np.array([[1.1, .1], [-.05, .9]]) * rng.uniform(.7, 1.4)
    W_, H_ = [(640, 480), (1280, 720), (480, 640)][i % 3]; px = (pts - pts.min(0)) / (pts.max(0) - pts.min(0)).max() * min(W_, H_) * .6 + [W_ * .2, H_ * .2]
    cases.append({"lm": (px / [W_, H_]).tolist(), "W": W_, "H": H_, "feat": features(px).tolist(), "probs": forward(features(px)).tolist()})
json.dump({"labels": labels, "cases": cases}, open(ROOT / "tests/fixtures/parity.json", "w")); print("parity.json cases:", len(cases))

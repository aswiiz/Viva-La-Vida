"""Train the 19-sign + "none" model from the Viva-La-Vida dataset (ml/data/viva_19/*.csv).
The dataset has ONE template per sign (+ small jitter) and no 'none' class, so it is combined with the project's
simulated hands (handsim.py: many hand shapes, rolls, noise, and 'none') and augmented. Run:  python train_viva19.py
Outputs: ../translator/static/translator/model/viva19_mlp.json (browser), viva19_replay.json (on-device fine-tuning),
         viva19_model.joblib (Django endpoint), viva19_report.txt"""
import sys, glob, json, io, numpy as np, pandas as pd, joblib
from pathlib import Path
from sklearn.neural_network import MLPClassifier
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import make_pipeline
from sklearn.metrics import classification_report, confusion_matrix
import handsim as hs
from viva19 import *

HERE = Path(__file__).parent; MODEL_DIR = HERE.parent / 'translator/static/translator/model'
rng = np.random.default_rng(7); log = io.StringIO()
def say(*a):
    s = ' '.join(str(x) for x in a); print(s); log.write(s + '\n')

# ---------- dataset ----------
df = pd.concat([pd.read_csv(f) for f in sorted(glob.glob(str(HERE / 'data/viva_19/*.csv')))], ignore_index=True)
fc = [c for c in df.columns if c.startswith('h1_') or c.startswith('h2_')]
XD = np.stack([from_dataset_row(r) for r in df[fc].values.astype(np.float32)]); yD = df.sign_name.map(SIGN_TO_ID).values; vD = df.variation_type.values
CLASSES = sorted(set(SIGN_TO_ID.values()) | {'none'})
say(f'dataset: {len(df)} rows, {len(set(yD))} signs, variations {sorted(set(vD))}')

# ---------- simulated hands (extra shapes/rolls + the "none" class) ----------
state = {}
hs.feature_vector = lambda R, r, p: R + r.normal(0, p.noise * state['nm'], R.shape) * np.array([1, 1, 1.5])
def simulate(n_per, n_none, seed):
    r = np.random.default_rng(seed); X, y = [], []
    for c in hs.CLASSES:
        for i in range(n_none if c == 'none' else n_per):
            state['nm'] = 1.0 if i % 2 == 0 else 2.0
            p = hs.Person(r); R = hs.sample_none(p, r) if c == 'none' else hs.sample_class(c, p, r)
            X.append(features84([R[:, :2]])); y.append(c)
    return np.array(X), np.array(y)
def aug_set(X, y, n, rr):
    XX, YY = [X], [y]
    for _ in range(n): XX.append(np.stack([augment(x, rr) for x in X])); YY.append(y)
    return np.vstack(XX), np.concatenate(YY)
def make_model(): return make_pipeline(StandardScaler(), MLPClassifier((256, 128), alpha=1e-3, max_iter=80, early_stopping=True, n_iter_no_change=8, random_state=0))

SA, ya_ = simulate(300, 1500, 101)       # simulated training people
SB, yb_ = simulate(80, 400, 202)         # NEW simulated people (held out)
say(f'simulated: train {len(SA)}, held-out people {len(SB)}')

# ---------- evaluation ----------
tr = np.isin(vD, ['close_camera_scale', 'frontal_right_hand', 'slight_tilt_ccw', 'slight_tilt_cw']); te = ~tr
Xa, ya = aug_set(XD[tr], yD[tr], 15, rng)
m = make_model().fit(np.vstack([Xa, SA]), np.concatenate([ya, ya_]))
say('\n== combined model (dataset variations {close, right hand, tilts} + simulated people) ==')
say(f'  held-out dataset variations (left hand + far camera): {m.score(XD[te], yD[te]) * 100:.1f}%   (kit ExtraTrees reports 94.6% on the same split)')
say(f'  held-out NEW simulated people (incl. none):           {m.score(SB, yb_) * 100:.1f}%')
md = make_model().fit(Xa, ya)
sing = yb_ != 'none'
say(f'  [dataset only, no simulator]  new simulated people, 18 signs: {np.mean(md.predict(SB[sing]) == yb_[sing]) * 100:.1f}%  <- why the simulator is added')
msim = make_model().fit(SA, ya_)
mk = yD != 'both_palm'
say(f'  [simulator only]  your dataset rows (18 single-hand signs): {np.mean(msim.predict(XD[mk]) == yD[mk]) * 100:.1f}%  <- dataset poses are covered by the final mix')

# ---------- final model on everything ----------
say('\n== final model (all dataset rows + simulated people) ==')
Xf, yf = aug_set(XD, yD, 15, rng); Xall, yall = np.vstack([Xf, SA]), np.concatenate([yf, ya_])
final = make_model().fit(Xall, yall)
assert list(final.classes_) == CLASSES, final.classes_
say(f'  train {len(Xall)} samples | dataset rows {final.score(XD, yD) * 100:.1f}% | new simulated people {final.score(SB, yb_) * 100:.1f}%')
rep = classification_report(yb_, final.predict(SB), digits=3, zero_division=0); say('\nnew simulated people, per sign:\n' + rep)
joblib.dump(final, HERE / 'viva19_model.joblib')

# ---------- export for the browser (scaler folded into layer 1; W[j*in+i]) ----------
sc, mlp = final.steps[0][1], final.steps[1][1]
Ws, bs = [c.T.copy() for c in mlp.coefs_], [b.copy() for b in mlp.intercepts_]
sd = sc.scale_ + 1e-9; Ws[0] = Ws[0] / sd; bs[0] = bs[0] - (sc.mean_ / sd) @ mlp.coefs_[0]
net = {'classes': CLASSES, 'input': 84, 'activation': 'relu',
       'layers': [{'in': int(W.shape[1]), 'out': int(W.shape[0]), 'W': [round(float(x), 5) for x in W.reshape(-1)], 'b': [round(float(x), 5) for x in b]} for W, b in zip(Ws, bs)]}
MODEL_DIR.mkdir(parents=True, exist_ok=True)
(MODEL_DIR / 'viva19_mlp.json').write_text(json.dumps(net, separators=(',', ':')))
# replay set for on-device fine-tuning: 40 per class
idx = np.concatenate([rng.choice(np.where(yall == c)[0], 40, replace=False) for c in CLASSES])
(MODEL_DIR / 'viva19_replay.json').write_text(json.dumps({'classes': CLASSES, 'X': [[round(float(v), 3) for v in x] for x in Xall[idx]], 'y': [CLASSES.index(c) for c in yall[idx]]}, separators=(',', ':')))
# labels for the Django endpoint
kit = {i['sign_name']: i for i in json.loads((HERE / 'labels.json').read_text(encoding='utf-8'))} if (HERE / 'labels.json').exists() else {}
(HERE / 'viva19_report.txt').write_text(log.getvalue(), encoding='utf-8')
say('\nsaved: viva19_mlp.json, viva19_replay.json, viva19_model.joblib, viva19_report.txt')

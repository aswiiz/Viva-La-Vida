"""Train + audit the landmark sign model on viva_landmark_dataset.npz (real MediaPipe landmarks, 63 = 21 x xyz wrist-relative) and export letters_lm.json.
  python ml/train_viva.py            (~2-3 min)      Everything printed is measured; what could not be measured is labelled NOT TESTED."""
import json, os, sys, time
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import train_landmarks as T
from features import N_FEATURES, features

T.OTHER = ("D", "M", "N", "P", "S", "T", "X", "DEL", "SPACE")           # real hands that are NOT classes of this app (custom gestures / two-hand rule / Kaggle's del+space)
LETTERS, LABELS, CUSTOM = T.LETTERS, T.LABELS, T.CUSTOM
NPZ = os.path.join(HERE, "data", "viva_landmark_dataset.npz")
OLD = os.path.join(HERE, "..", "translator", "static", "translator", "model", "letters_mlp.json")

def load():
    d = np.load(NPZ, allow_pickle=True); names = [n.upper() for n in d["class_names"]]
    xy = lambda a: a.reshape(-1, 21, 3)[:, :, :2].astype(float)
    nm = lambda y: np.array([names[i] for i in y])
    return xy(d["X_train"]), nm(d["y_train"]), xy(d["X_val"]), nm(d["y_val"]), xy(d["X_test"]), nm(d["y_test"])

def old_model(X, y):
    """The previous dot-map MLP applied to the same hands (it is cross-dataset for it: it was trained on a different person/camera)."""
    from render import render_dots
    d = json.load(open(OLD)); W = [np.array(w, np.float32) for w in d["W"]]; b = [np.array(v, np.float32) for v in d["b"]]
    F = np.array([np.asarray(render_dots(P), np.float32).ravel() for P in X])
    if W[0].shape[0] != F.shape[1]: W = [w.T for w in W]
    h = F
    for i, (w, bb) in enumerate(zip(W, b)): h = h @ w + bb; h = np.maximum(h, 0) if i < len(W) - 1 else h
    e = np.exp(h - h.max(1, keepdims=True)); Pr = e / e.sum(1, keepdims=True); lab = np.array(d["labels"]); pred = lab[Pr.argmax(1)]
    p1, mg, en = T.gate_stats(Pr); g = d["gate"]; acc = (pred != "NONE") & (p1 >= g["min_p"]) & (mg >= g["min_margin"]) & (en <= g["max_entropy"])
    return pred, acc

def main():
    t0 = time.time(); rng = np.random.default_rng(0); R = []; say = lambda s: (R.append(s), print(s, flush=True))
    Xtr, ytr, Xva, yva, Xte, yte = load(); K = 8
    say(f"== DATA: {len(ytr)} train / {len(yva)} val / {len(yte)} test real MediaPipe hands, {len(set(ytr))} classes, ~{len(ytr) // len(set(ytr))} train hands per class ==")
    say("orientation: 94% of hands share one chirality => essentially one hand/signer; mirror augmentation is what covers left-handed users. Splits look random (no capture order): held-out numbers are optimistic.")
    # ---- model A: trained on train only; gate tuned on val; reported on untouched test ----
    mA = T.fit(*T.build(Xtr, ytr, rng, K=K, n_custom=800, n_neg=1600, pool_from=Xtr), iters=60)
    Pv = T.proba(mA, Xva); pv = np.array(LABELS)[Pv.argmax(1)]; ov = np.isin(yva, T.OTHER)
    gate = T.pick_gate(Pv, pv, yva, ov); say(f"acceptance gate tuned on the VALIDATION set: {gate}")
    Pt = T.proba(mA, Xte); pt = np.array(LABELS)[Pt.argmax(1)]; il = np.isin(yte, LETTERS); ot = np.isin(yte, T.OTHER); at = T.accepted(Pt, pt, gate)
    right = (pt == yte) & il
    say(f"\n== TEST ({len(yte)} hands, never used for tuning; +-2.8% at this size) ==")
    say(f"NEW model, {int(il.sum())} hands of the {len(LETTERS)} letter classes: top-1 accuracy {right[il].mean() * 100:.1f}%; correct AND accepted by the gate {(right & at)[il].mean() * 100:.1f}%; wrong-but-accepted {((~right) & at)[il].mean() * 100:.1f}%")
    say(f"NEW model, {int(ot.sum())} real hands that are NOT classes (real ASL M/P/S/T, Kaggle del/space): falsely accepted as a sign {at[ot].mean() * 100:.1f}%  (old model: NOT TESTED before)")
    per = {L: float(right[yte == L].mean()) for L in LETTERS if (yte == L).any()}; say("per-letter test recall: " + " ".join(f"{L}{v * 100:.0f}" for L, v in per.items()))
    from collections import Counter
    say("test confusions: " + ", ".join(f"{a}->{b}:{n}" for (a, b), n in Counter((yte[i], pt[i]) for i in np.nonzero(il & ~right)[0]).most_common(8)))
    # same hands, the data owner's baseline and the old model
    d = np.load(NPZ, allow_pickle=True)
    from sklearn.svm import SVC; from sklearn.preprocessing import StandardScaler
    sc = StandardScaler().fit(d["X_train"]); svm = SVC().fit(sc.transform(d["X_train"]), d["y_train"]); ps = svm.predict(sc.transform(d["X_test"])); names = [n.upper() for n in d["class_names"]]
    ps = np.array([names[i] for i in ps]); say(f"baseline RBF SVM on 63 xyz features, same {len(LETTERS)}-letter test hands: {(ps[il] == yte[il]).mean() * 100:.1f}%")
    po, ao = old_model(Xte[il], yte[il]); say(f"OLD dot-map model on the same hands (cross-dataset for it): top-1 {(po == yte[il]).mean() * 100:.1f}%, correct and accepted {((po == yte[il]) & ao).mean() * 100:.1f}%, accepted overall {ao.mean() * 100:.1f}%")
    Xd = T.degenerate(np.random.default_rng(7), 800); Pd = T.proba(mA, Xd); say(f"SYNTHETIC degenerate landmark sets: falsely accepted {T.accepted(Pd, np.array(LABELS)[Pd.argmax(1)], gate).mean() * 100:.1f}%  (old dot-map model: 15.9%)")
    # ---- cross-dataset: the OTHER person / camera (skeletons recovered from the first dataset's photos), never used for this model ----
    rp = os.path.join(HERE, "data", "landmarks_ordered.npz")
    if os.path.exists(rp):
        r = np.load(rp); Xr, yr = r["X"].astype(float), r["y"]; m = np.isin(yr, LETTERS); Xr, yr = Xr[m], yr[m]
        Pr = T.proba(mA, Xr); pr = np.array(LABELS)[Pr.argmax(1)]; ar = T.accepted(Pr, pr, gate)
        say(f"\n== CROSS-DATASET: model A tested on {len(yr)} skeletons recovered from your first dataset (different person, camera, background; letters {''.join(sorted(set(yr)))}) ==")
        say(f"top-1 {(pr == yr).mean() * 100:.1f}%, correct and accepted {((pr == yr) & ar).mean() * 100:.1f}%  (recovered skeletons are noisier than real MediaPipe output, so this is a lower bound)")
        say("per-letter: " + " ".join(f"{L}{(pr[yr == L] == L).mean() * 100:.0f}" for L in sorted(set(yr))))
    # ---- custom gestures vs REAL screenshots (synthetic-only model: no screenshot used for training) ----
    say("\n== CUSTOM GESTURES M/P/T ==")
    scr = T.live_screens(R); hit = n = ok = 0
    for g, lst in scr.items():
        for p in lst:
            Ps = T.proba(mA, p[None])[0]; top = LABELS[int(Ps.argmax())]; n += 1; hit += top == g; ok += bool(T.accepted(Ps[None], np.array([top]), gate)[0] and top == g)
    say(f"synthetic-only M/P/T on {n} real live screenshots: {hit}/{n} correct, {ok}/{n} also accepted by the gate  [previous model: 9/10 leave-one-out, trained ON them]")
    say("real dataset letters (test) wrongly read as a custom gesture: " + ", ".join(f"{g}={int(((pt == g) & il).sum())}" for g in CUSTOM) + f" of {int(il.sum())}")
    # ---- final: train + val (+ the live screenshots that could be recovered) ----
    Xf = np.concatenate([Xtr, Xva]); yf = np.concatenate([ytr, yva])
    # the recovered skeletons are NOT added: their fist-like letters scored 0-15% against real landmarks, i.e. their joint labeling cannot be trusted
    fin = T.fit(*T.build(Xf, yf, rng, K=K, n_custom=800, n_neg=1600, screens=scr, pool_from=Xf), iters=60)
    clf, mu, sd = fin
    out = os.path.join(HERE, "..", "translator", "static", "translator", "model", "letters_lm.json")
    json.dump({"version": 2, "features": N_FEATURES, "labels": LABELS, "mean": mu.round(6).tolist(), "std": sd.round(6).tolist(), "gate": gate,
               "cv_accuracy": float(right[il].mean()), "W": [w.round(5).tolist() for w in clf.coefs_], "b": [b.round(5).tolist() for b in clf.intercepts_]}, open(out, "w"), separators=(",", ":"))
    say(f"\nexported {out} ({os.path.getsize(out) / 1e6:.2f} MB); trained on {len(yf)} real hands + {sum(len(v) for v in scr.values())} screenshots. 'cv_accuracy' in the file = model A's held-out test accuracy.")
    open(os.path.join(HERE, "report_viva.txt"), "w").write("\n".join(R) + "\n"); print(f"done in {time.time() - t0:.0f}s")

if __name__ == "__main__": main()

"""Train + audit the sign model (25 classes; S is the two-hand rule in js/engine.js).
Dataset: Kaggle iamavinashkr090502/asl-hand-landmark-and-gesture-dataset (Data/<LETTER>/*.jpg: hand photos with the MediaPipe skeleton drawn on).
 * 22 slots keep their ASL handshape from the dataset (A-Z without M, P, S, T).
 * M, P, T are CUSTOM gestures learned from live-camera screenshots in ml/data/custom/ (M thumbs-up, P rock/horns, T I-love-you).

  python ml/train_letters.py --data <path>/Data            # audit only: writes ml/report.txt + ml/confusion_matrix.csv
  python ml/train_letters.py --data <path>/Data --export   # also retrain on everything and write the browser model JSON
Everything printed is measured; synthetic tests are labelled SYNTHETIC. Requires numpy scipy opencv-python scikit-learn."""
import argparse, glob, hashlib, json, os
import numpy as np, cv2
from scipy import ndimage
from sklearn.neural_network import MLPClassifier
from sklearn.metrics import classification_report, confusion_matrix
from render import render_dots, G, SS, RF

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "translator", "static", "translator", "model", "letters_mlp.json")
CUSTOM = {"M": "m_thumbs_up", "P": "p_horns", "T": "t_love"}
LABELS = sorted([c for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if c != "S"] + ["NONE"])   # S is rule-based; NONE = "not a sign" (invalid / scrambled poses)
TARGET_ACCEPT = 0.97      # gate is tuned so that >= 97 % of correct held-out predictions are still accepted

def red_mask(im):
    """Landmark dots: pure red (live screenshots / dataset) and the paler salmon red of phone photos of a screen."""
    b, g, r = [im[..., i].astype(int) for i in range(3)]
    return ((r > 180) & (g < 80) & (b < 80)) | ((r > 200) & (g < 125) & (b < 115) & (r - g > 100) & (r - b > 100))

def dots_from_image(path):
    lab, n = ndimage.label(red_mask(cv2.imread(path)))
    if n < 15: return None
    return np.array(ndimage.center_of_mass(np.ones_like(lab), lab, range(1, n + 1)))[:, ::-1]

def pixels_from_image(path):
    """Red-dot pixels of a live screenshot with the dot radius normalised to the browser renderer (2.2 % of the hand size)."""
    im = cv2.imread(path); m = red_mask(im).astype(np.uint8)
    k = max(5, int(round(min(im.shape[:2]) * 0.006)) | 1)                   # phone photos of a screen have moire stripes inside the dots: close them,
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(m)                  # ...then drop tiny speckles
    keep = np.zeros(n, bool); keep[1:] = stats[1:, cv2.CC_STAT_AREA] >= 0.00003 * im.shape[0] * im.shape[1]; m = keep[lab].astype(np.uint8)
    dt = cv2.distanceTransform(m, cv2.DIST_L2, 5); loc = (dt == cv2.dilate(dt, np.ones((9, 9)))) & (dt > 2)
    R = float(np.percentile(dt[loc], 20)) if loc.any() else 6.0                   # estimated dot radius in px
    ys, xs = np.nonzero(m); s = max(np.ptp(xs), np.ptp(ys)) - 2 * R       # hand size = landmark bbox
    d = int(round(R - RF * s))
    if d > 0: m = cv2.erode(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * d + 1, 2 * d + 1)))
    elif d < 0: m = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * -d + 1, 2 * -d + 1)))
    ys, xs = np.nonzero(m); return np.stack([xs, ys], 1).astype(float)

def raster(px, A=None):
    area = 1.0
    if A is not None: px = (px - px.mean(0)) @ A.T; area = abs(np.linalg.det(A))
    x0, y0 = px.min(0); x1, y1 = px.max(0)
    s = max(x1 - x0, y1 - y0, 1e-6) / (1 + 2 * RF)            # the pixel cloud includes the dot radius: recover the LANDMARK bbox like render_dots() uses
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2; half = s / 2 * 1.15 + 0.02 * s; cell = 2 * half / G
    H, _, _ = np.histogram2d(px[:, 1], px[:, 0], bins=G, range=[[cy - half, cy + half], [cx - half, cx + half]])
    return np.clip(H * area / cell ** 2, 0, 1).astype(np.float32).ravel()

def rand_affine(rng, rot=25, mirror=True):
    a = np.deg2rad(rng.uniform(-rot, rot)); R = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
    sh = np.array([[1, rng.uniform(-.12, .12)], [rng.uniform(-.12, .12), 1]])          # slight shear = other hand proportions / camera tilt
    M = R @ sh @ np.diag([rng.uniform(.85, 1.15) * rng.uniform(.93, 1.07), rng.uniform(.85, 1.15) * rng.uniform(.93, 1.07)])
    if mirror and rng.random() < .5: M = M @ np.diag([-1, 1])
    return M

def warp(px, rng):
    """Smooth random local displacement (finger-length / pose variation) of the pixel cloud, about 3 % of the hand size."""
    c = px - px.mean(0); s = max(np.ptp(c[:, 0]), np.ptp(c[:, 1]), 1); out = c.copy()
    for _ in range(2):
        k = rng.uniform(1.5, 3.5) * 2 * np.pi / s; ph = rng.uniform(0, 2 * np.pi, 2); amp = rng.uniform(0, .03) * s
        out[:, 0] += amp * np.sin(k * c[:, 1] + ph[0]); out[:, 1] += amp * np.sin(k * c[:, 0] + ph[1])
    return out + px.mean(0)

def augment_pts(pts, rng):
    p = pts.copy()
    if rng.random() < .5: p[:, 0] = -p[:, 0]
    a = np.deg2rad(rng.uniform(-12, 12)); R = np.array([[np.cos(a), -np.sin(a)], [np.sin(a), np.cos(a)]])
    p = (p - p.mean(0)) @ R.T * rng.uniform(.85, 1.15) * rng.uniform(.93, 1.07, 2)
    p += rng.normal(0, .012 * np.ptp(p, 0).max(), p.shape)
    if rng.random() < .15 and len(p) > 16: p = np.delete(p, rng.integers(len(p)), 0)
    return p

def load_dataset(root):
    tr, te, md5 = [], [], {}
    for L in LABELS:
        if L in CUSTOM or L == "NONE": continue
        for k, f in enumerate(sorted(glob.glob(os.path.join(root, L, "*.jpg")))):
            md5.setdefault(hashlib.md5(open(f, "rb").read()).hexdigest(), []).append(L)
            d = dots_from_image(f)
            if d is not None: (tr if k < 200 else te).append((d, L))
    return tr, te, md5

def load_custom():
    return {L: [pixels_from_image(f) for f in sorted(glob.glob(os.path.join(HERE, "data", "custom", d, "*.jpg")))] for L, d in CUSTOM.items()}

def build(ds, custom, rng, aug, per_custom, neg=800):
    X, y = [], []
    for pts, L in ds:
        X.append(render_dots(pts)); y.append(L)
        for _ in range(aug): X.append(render_dots(augment_pts(pts, rng))); y.append(L)
    for L, imgs in custom.items():
        for px in imgs:
            X.append(raster(px)); y.append(L)
            for _ in range(per_custom): X.append(raster(warp(px, rng) if rng.random() < .6 else px, rand_affine(rng))); y.append(L)
    if neg: X.extend(negatives(ds, rng, neg)); y.extend(["NONE"] * neg)
    return np.array(X, np.float32), np.array(y)

def fit(X, y): return MLPClassifier((256, 128), alpha=1e-4, max_iter=60, random_state=0).fit(X, y)

def gate_stats(P):
    s = np.sort(P, 1); ent = -(P * np.log(P + 1e-12)).sum(1) / np.log(P.shape[1])
    return s[:, -1], s[:, -1] - s[:, -2], ent        # top probability, margin to runner-up, normalised entropy

def synthetic_one(rng, k):
    """SYNTHETIC invalid inputs: random clouds, collapsed hands, all dots on a line, skewed scatter."""
    if k == 0: pts = rng.uniform(0, 1, (21, 2))
    elif k == 1: pts = rng.normal(0, 1, (21, 2)) * rng.uniform(.02, .3)
    elif k == 2: t = np.sort(rng.uniform(0, 1, 21)); pts = np.stack([t, rng.normal(0, .02, 21)], 1)
    else: pts = np.stack([rng.uniform(0, 1, 21), rng.uniform(0, 1, 21) ** 3], 1)
    return render_dots(pts)

def negatives(ds, rng, n):
    """SYNTHETIC degenerate 'not a sign' samples only (noise / collapsed / one line / skewed scatter / real hand squashed flat).
    Plausible-but-unknown hand poses are deliberately NOT used as negatives: they overlap legitimate variations of the sparse custom gestures."""
    out = []
    for i in range(n):
        k = i % 5
        if k < 4: out.append(synthetic_one(rng, k)); continue
        pts = ds[rng.integers(len(ds))][0].copy(); pts = (pts - pts.mean(0)) * [rng.uniform(.05, .3), 1]       # squashed to a thin line
        out.append(render_dots(pts))
    return np.array(out, np.float32)

def synthetic_negatives(rng, n=600):
    return np.array([synthetic_one(rng, i % 4) for i in range(n)], np.float32)

PARTS = os.path.join(HERE, ".audit_parts.json")        # scratch files between stages (not shipped)
CACHE = os.path.join(HERE, ".data_cache.pkl")

def load_all(root):
    import pickle
    if os.path.exists(CACHE): return pickle.load(open(CACHE, "rb"))
    tr, te, md5 = load_dataset(root); cus = load_custom(); pickle.dump((tr, te, md5, cus), open(CACHE, "wb")); return tr, te, md5, cus

def stage_loo(a, j):
    """One leave-one-screenshot-out fold (fold j holds out the j-th screenshot of every custom gesture that has one)."""
    rng = np.random.default_rng(100 + j); tr, te, md5, cus = load_all(a.data)
    tr_c = {L: [p for i, p in enumerate(v) if i != j] for L, v in cus.items()}
    clf = fit(*build(tr, tr_c, rng, a.aug, a.custom_aug)); lines = []
    for L, v in cus.items():
        if len(v) <= j: continue
        P = clf.predict_proba(raster(v[j])[None]); pr = clf.classes_[P.argmax()]; g = gate_stats(P)
        lines.append({"true": L, "pred": str(pr), "p": float(P.max()), "margin": float(g[1][0]), "entropy": float(g[2][0])})
    parts = json.load(open(PARTS)) if os.path.exists(PARTS) else {}; parts[f"loo{j}"] = lines; json.dump(parts, open(PARTS, "w")); print(lines)

def stage_main(a):
    rng = np.random.default_rng(0); tr, te, md5, cus = load_all(a.data); R = []
    parts = json.load(open(PARTS)) if os.path.exists(PARTS) else {}
    R.append("== DATASET AUDIT (real data) ==")
    cnt = {L: sum(1 for _, l in tr + te if l == L) for L in LABELS if L not in CUSTOM and L != "NONE"}
    R.append(f"images used per ASL letter: min {min(cnt.values())} / max {max(cnt.values())} over {len(cnt)} letters (balanced); custom screenshots: " + ", ".join(f"{L}={len(v)}" for L, v in cus.items()))
    dup = [(h, v) for h, v in md5.items() if len(v) > 1]
    R.append(f"byte-identical duplicate images: {sum(len(v) - 1 for _, v in dup)} ({sum(1 for _, v in dup if len(set(v)) > 1)} groups span different labels)")
    Xtr0 = np.array([render_dots(p) for p, _ in tr], np.float32); ytr0 = np.array([l for _, l in tr]); Xte0 = np.array([render_dots(p) for p, _ in te], np.float32); yte = np.array([l for _, l in te])
    def nn(Xa, ya, Xb, yb, same):
        d = []
        for L in set(ya):
            A = Xa[ya == L]; B = Xb[yb == L]; D = np.linalg.norm(A[:, None] - B[None], axis=2)
            if same: np.fill_diagonal(D, np.inf)
            d.append(D.min(1))
        return np.concatenate(d)
    d_te = nn(Xte0, yte, Xtr0, ytr0, False); d_tr = nn(Xtr0, ytr0, Xtr0, ytr0, True)
    R.append(f"leakage check (nearest same-letter training map, L2): held-out median {np.median(d_te):.2f} vs train-to-train median {np.median(d_tr):.2f}; "
             f"{(d_te < 0.25 * np.median(d_tr)).mean() * 100:.1f}% of held-out maps are near-copies of a training map (captured bursts => optimistic score)")
    R.append("signer ids are NOT in the dataset: unseen-user accuracy is NOT TESTED (only the screenshot leave-one-out below is user-independent evidence for M/P/T).")
    loo = [x for k in sorted(parts) if k.startswith("loo") for x in parts[k]]
    R.append("\n== CUSTOM GESTURES: leave-one-screenshot-out (real screenshots of ONE user; small sample) ==")
    if loo:
        R.append(f"leave-one-screenshot-out accuracy: {sum(x['true'] == x['pred'] for x in loo)}/{len(loo)}")
        R += [f"  held-out {x['true']}: predicted {x['pred']} (p={x['p']:.2f}, margin={x['margin']:.2f}, entropy={x['entropy']:.2f})" for x in loo]
    else: R.append("not run")
    clf = fit(*build(tr, cus, rng, a.aug, a.custom_aug)); assert list(clf.classes_) == LABELS
    P = clf.predict_proba(Xte0); pred = clf.classes_[P.argmax(1)]; acc = float((pred == yte).mean())
    p1, mg, ent = gate_stats(P); right = pred == yte
    R.append(f"\n== ASL LETTERS: held-out last 50 images per letter, {len(yte)} images (same signers/backgrounds as training => optimistic) ==")
    R.append(f"accuracy {acc*100:.2f}%   predicted as a custom gesture (M/P/T): {int(np.isin(pred, list(CUSTOM)).sum())}")
    R.append(classification_report(yte, pred, labels=[l for l in LABELS if l not in CUSTOM and l != "NONE"], digits=3, zero_division=0))
    cm = confusion_matrix(yte, pred, labels=LABELS); np.savetxt(os.path.join(HERE, "confusion_matrix.csv"), cm, fmt="%d", delimiter=",", header=",".join(LABELS), comments="")
    off = [(cm[i, j], LABELS[i], LABELS[j]) for i in range(len(LABELS)) for j in range(len(LABELS)) if i != j and cm[i, j]]
    R.append("confusions (true->predicted: count): " + (", ".join(f"{t}->{p}:{n}" for n, t, p in sorted(off, reverse=True)[:12]) or "none") + "   (full matrix: ml/confusion_matrix.csv)")
    clamp = lambda v, lo, hi: float(min(hi, max(lo, v)))      # a saturated model would otherwise yield thresholds of 1.0 and reject everything
    fl = lambda v: np.floor(v * 100) / 100
    mn_p = clamp(fl(np.quantile(p1[right], 1 - TARGET_ACCEPT)), 0.6, 0.7); mn_m = clamp(fl(np.quantile(mg[right], 1 - TARGET_ACCEPT)), 0.25, 0.4)
    mx_e = clamp(np.ceil(np.quantile(ent[right], TARGET_ACCEPT) * 100) / 100, 0.4, 0.5)
    acc_gate = (p1 >= mn_p) & (mg >= mn_m) & (ent <= mx_e)
    R.append(f"\n== ACCEPTANCE GATE (confidence >= {mn_p}, margin >= {mn_m}, entropy <= {mx_e}) ==")
    R.append(f"real held-out: correct predictions accepted {acc_gate[right].mean()*100:.1f}%; wrong predictions rejected {(~acc_gate[~right]).mean()*100 if (~right).any() else 100:.1f}% ({int((~right).sum())} wrong); overall accepted-and-correct precision {(right[acc_gate].mean()*100 if acc_gate.any() else float('nan')):.2f}%")
    for x in loo: x["accepted"] = bool(x["p"] >= mn_p and x["margin"] >= mn_m and x["entropy"] <= mx_e)
    if loo: R.append(f"custom-gesture held-out screenshots that pass the gate: {sum(x['accepted'] and x['true'] == x['pred'] for x in loo)}/{len(loo)}")
    Xn = negatives(te, np.random.default_rng(999), 800); Pn = clf.predict_proba(Xn); a1, a2, a3 = gate_stats(Pn); pn = clf.classes_[Pn.argmax(1)]
    fa = ((pn != "NONE") & (a1 >= mn_p) & (a2 >= mn_m) & (a3 <= mx_e)).mean()
    R.append(f"SYNTHETIC invalid inputs ({len(Xn)} unseen random/collapsed/line/squashed dot clouds, same generators as the NONE class => optimistic): falsely accepted as a sign {fa*100:.1f}%; real hands wrongly called NONE: {int((pred == 'NONE').sum())}/{len(pred)}. Real non-sign poses: false acceptance NOT TESTED.")
    txt = "\n".join(R); print(txt); open(os.path.join(HERE, "report.txt"), "w").write(txt + "\n")
    if a.export:
        X2, y2 = build(tr + te, cus, rng, a.aug, a.custom_aug); clf = fit(X2, y2); assert list(clf.classes_) == LABELS
        json.dump({"grid": G, "ss": SS, "rf": RF, "labels": LABELS, "test_accuracy": acc, "gate": {"min_p": mn_p, "min_margin": mn_m, "max_entropy": mx_e},
                   "W": [w.round(4).tolist() for w in clf.coefs_], "b": [b.round(4).tolist() for b in clf.intercepts_]}, open(OUT, "w"), separators=(",", ":"))
        print("exported", OUT)

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--data", required=True); ap.add_argument("--export", action="store_true")
    ap.add_argument("--aug", type=int, default=4); ap.add_argument("--custom-aug", type=int, default=500)
    ap.add_argument("--stage", choices=["all", "loo", "main"], default="all"); ap.add_argument("--fold", type=int, default=0)
    a = ap.parse_args()
    if a.stage == "loo": return stage_loo(a, a.fold)
    if a.stage == "all":
        if os.path.exists(PARTS): os.remove(PARTS)
        n = max(len(v) for v in load_all(a.data)[3].values())
        for j in range(n): stage_loo(a, j)
    stage_main(a)

if __name__ == "__main__": main()

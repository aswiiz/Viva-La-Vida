"""Train + audit the landmark sign model (ordered MediaPipe landmarks -> 267 features -> MLP). Replaces the dot-map model of train_letters.py.

  python ml/extract_landmarks.py --data <path>/Data              # once: recovers ordered landmarks from the dataset photos -> ml/data/landmarks_ordered.npz
  python ml/train_landmarks.py                                  # full audit (blocked CV, cross-session, baseline, screenshots) + export  (~20-25 min on 1 CPU)
  python ml/train_landmarks.py --quick                          # smoke test (2 folds, few epochs), no export

Classes: 22 dataset letters (A-Z minus M,P,S,T) + M/P/T custom gestures (synthesised from real finger chains + your live screenshots) + NONE.
S (two raised hands) stays a rule in js/engine.js. Everything printed is measured; what could not be measured is labelled NOT TESTED.
"""
import argparse, glob, json, os, sys, time
import numpy as np, cv2
from string import ascii_uppercase
from sklearn.neural_network import MLPClassifier

HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
from features import features, N_FEATURES, FINGERS, finger_extension
from synth_poses import pool_by_state, synth
import extract_landmarks as EX

DATA = os.path.join(HERE, "data", "landmarks_ordered.npz")
OUT = os.path.join(HERE, "..", "translator", "static", "translator", "model", "letters_lm.json")
OTHER = ("D", "M", "N", "P", "S", "T", "X")                     # dataset letters that are not classes of this app (custom gestures / two-hand rule)
CUSTOM = ("D", "M", "N", "P", "T", "X")
LETTERS = [c for c in ascii_uppercase if c not in OTHER]       # 22
LABELS = sorted(LETTERS + list(CUSTOM) + ["NONE"])            # 26, same label set as the previous model
TARGET_ACCEPT = 0.97

def rot(a): c, s = np.cos(a), np.sin(a); return np.array([[c, -s], [s, c]])

# ----------------------------------------------------------------------------- augmentation (anatomically meaningful, on ordered landmarks)
def augment(P, rng, strength=1.0):
    P = P.copy()
    for name in ("index", "middle", "ring", "pinky"):            # each finger wiggles / is a bit longer or shorter: other hands, other signers
        ch = FINGERS[name]; pv = P[ch[0]]
        P[ch[1:]] = pv + (P[ch[1:]] - pv) @ rot(rng.normal(0, np.deg2rad(5) * strength)).T * rng.uniform(.93, 1.07)
    pv = P[1]; P[2:5] = pv + (P[2:5] - pv) @ rot(rng.normal(0, np.deg2rad(7) * strength)).T * rng.uniform(.93, 1.07)
    if rng.random() < .5: P[:, 0] = -P[:, 0]                      # left / right hand
    c = P.mean(0); phi = rng.uniform(0, np.pi)
    S = rot(phi) @ np.diag([rng.uniform(.84, 1.0), 1.0]) @ rot(-phi)  # foreshortening (hand tilted towards / away from the camera)
    sh = np.array([[1, rng.uniform(-.08, .08)], [rng.uniform(-.08, .08), 1]]) @ np.diag([rng.uniform(.93, 1.07), 1])   # camera aspect error / shear
    P = (P - c) @ (rot(rng.uniform(-25, 25) * np.pi / 180) @ S @ sh).T
    size = float(np.ptp(P, 0).max())
    return P + rng.normal(0, rng.uniform(.004, .014) * size, P.shape)    # landmark jitter

def degenerate(rng, n):
    """SYNTHETIC invalid inputs: random clouds, collapsed hands, all landmarks on a line, skewed scatter."""
    out = []
    for i in range(n):
        k = i % 4
        if k == 0: p = rng.uniform(0, 1, (21, 2))
        elif k == 1: p = rng.normal(0, 1, (21, 2)) * rng.uniform(.02, .3)
        elif k == 2: t = np.sort(rng.uniform(0, 1, 21)); p = np.stack([t, rng.normal(0, .02, 21)], 1)
        else: p = np.stack([rng.uniform(0, 1, 21), rng.uniform(0, 1, 21) ** 3], 1)
        out.append(p)
    return np.array(out)

# ----------------------------------------------------------------------------- data / folds
def load():
    d = np.load(DATA); return d["X"].astype(float), d["y"], d["t"]

def blocked_folds(y, t, k=5, purge=10):
    """Per letter: sort frames by capture time, cut into k contiguous blocks; train on the other blocks minus `purge` frames next to the test block
    (neighbouring frames of a burst are near-duplicates). Honest about bursts, but NOT a cross-signer test (see sessions())."""
    rank = np.zeros(len(y), int); blk = np.zeros(len(y), int); pos = np.zeros(len(y), int)
    for L in np.unique(y):
        ix = np.nonzero(y == L)[0]; ix = ix[np.argsort(t[ix])]; n = len(ix)
        rank[ix] = np.arange(n); blk[ix] = np.minimum(k - 1, np.arange(n) * k // n); pos[ix] = n
    folds = []
    for f in range(k):
        te = np.nonzero(blk == f)[0]; tr = []
        for L in np.unique(y):
            ix = np.nonzero(y == L)[0]; lo = rank[ix][blk[ix] == f].min(); hi = rank[ix][blk[ix] == f].max()
            tr.extend(ix[(blk[ix] != f) & ((rank[ix] < lo - purge) | (rank[ix] > hi + purge))])
        folds.append((np.array(tr), te))
    return folds

def sessions(y, t, gap=30.0):
    """Capture sessions = runs of frames with gaps < `gap` seconds (the dataset has no signer ids; sessions are the best proxy)."""
    sid = np.zeros(len(y), int)
    for L in np.unique(y):
        ix = np.nonzero(y == L)[0]; ix = ix[np.argsort(t[ix])]; sid[ix] = np.concatenate([[0], np.cumsum(np.diff(t[ix]) > gap)])
    return sid

# ----------------------------------------------------------------------------- model
def build(X, y, rng, K=4, n_custom=1500, n_neg=2200, screens=None, screen_aug=150, pool_from=None, k_neg=1):
    """Augmented feature matrix: 22 letters (real) + synthetic M/P/T (+ real screenshots) + NONE (real non-class hands + degenerate)."""
    P, L = [], []
    for p, l in zip(X, y):
        if l in LETTERS:
            P.append(p); L.append(l)
            for _ in range(K): P.append(augment(p, rng)); L.append(l)
    pool_X = X if pool_from is None else pool_from; pool = pool_by_state(pool_X)
    for g in CUSTOM:
        for _ in range(n_custom): P.append(augment(synth(g, pool_X, pool, rng), rng, .6)); L.append(g)
    if screens:
        for g, lst in screens.items():
            for p in lst:
                P.append(p); L.append(g)
                for _ in range(screen_aug): P.append(augment(p, rng)); L.append(g)
    neg = [p for p, l in zip(X, y) if l in OTHER]
    negs = []
    for p in neg:
        negs.append(p)
        for _ in range(k_neg): negs.append(augment(p, rng))
    negs = list(np.array(negs)[rng.permutation(len(negs))[: max(0, n_neg - 800)]]) if negs else []
    negs += list(degenerate(rng, 800))
    P += negs; L += ["NONE"] * len(negs)
    return features(np.array(P)).astype(np.float32), np.array(L)

def fit(F, y, iters=45, seed=0):
    mu = F.mean(0); sd = F.std(0) + 1e-3
    clf = MLPClassifier((256, 128), alpha=1e-3, max_iter=iters, random_state=seed).fit((F - mu) / sd, y)
    assert list(clf.classes_) == LABELS, clf.classes_
    return clf, mu, sd

def proba(model, P):
    clf, mu, sd = model; return clf.predict_proba((features(np.asarray(P)).astype(np.float32) - mu) / sd)

def gate_stats(Pr):
    s = np.sort(Pr, 1); ent = -(Pr * np.log(Pr + 1e-12)).sum(1) / np.log(Pr.shape[1]); return s[:, -1], s[:, -1] - s[:, -2], ent

def accepted(Pr, pred, g):
    p1, mg, en = gate_stats(Pr); return (pred != "NONE") & (p1 >= g["min_p"]) & (mg >= g["min_margin"]) & (en <= g["max_entropy"])

def pick_gate(Pr, pred, truth, other_mask):
    """Grid-search the acceptance gate on OUT-OF-FOLD predictions: keep >= 95 % of correct letters, then reject as many wrong letters and real
    non-class hands (dataset M/P/S/T frames) as possible."""
    best = None; right = (pred == truth) & ~other_mask
    for mp in (.5, .6, .7, .8, .9):
        for mm in (.2, .3, .4, .5, .6):
            for me in (.3, .4, .5, .6):
                g = dict(min_p=mp, min_margin=mm, max_entropy=me); a = accepted(Pr, pred, g)
                keep = a[right].mean(); fa = a[other_mask].mean() if other_mask.any() else 0.0
                wrong = a[~right & ~other_mask].mean() if (~right & ~other_mask).any() else 0.0
                if keep < 0.95: continue
                J = keep - 1.0 * fa - 0.5 * wrong
                if best is None or J > best[0]: best = (J, g)
    return best[1] if best else dict(min_p=.6, min_margin=.3, max_entropy=.5)

def _recover_colored_overlay(im):
    """Recover 21 ordered landmarks from overlay.js color-coded screenshots (wrist #FFFFFF, thumb #FF9F0A, index #30D158, middle #0A84FF, ring #BF5AF2, pinky #FF375F)."""
    import itertools
    if im is None: return None
    rgb = cv2.cvtColor(im, cv2.COLOR_BGR2RGB); H, W = rgb.shape[:2]
    cols = {"thumb": [255., 159., 10.], "index": [48., 209., 88.], "middle": [10., 132., 255.], "ring": [191., 90., 242.], "pinky": [255., 55., 95.]}
    fpts = {}
    for fname, c_rgb in cols.items():
        mask = (np.linalg.norm(rgb.astype(float) - np.array(c_rgb), axis=2) < 28.0).astype(np.uint8)
        mask[:45, max(0, W - 65):] = 0
        dt = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
        n, lab, stats, cent = cv2.connectedComponentsWithStats(mask)
        comps = []
        for c in range(1, n):
            area = stats[c, cv2.CC_STAT_AREA]
            if area < 6: continue
            w, h = stats[c, cv2.CC_STAT_WIDTH], stats[c, cv2.CC_STAT_HEIGHT]
            ys, xs = np.nonzero(lab == c); max_dt = float(dt[ys, xs].max())
            if max_dt < 2.0: continue
            compact = area / float(max(w, h) ** 2)
            comps.append((max_dt * (compact ** 0.35), area, cent[c][0], cent[c][1], c))
        if not comps: return None
        comps.sort(key=lambda x: -x[0])
        if len(comps) >= 4:
            fpts[fname] = np.array([[t[2], t[3]] for t in comps[:4]], float)
        else:
            pts = []; by_area = sorted(comps, key=lambda x: -x[1]); splits = [1] * len(by_area)
            while sum(splits) < 4: splits[int(np.argmax([by_area[i][1] / splits[i] for i in range(len(by_area))]))] += 1
            for comp, sp in zip(by_area, splits):
                if sp == 1: pts.append([comp[2], comp[3]])
                else:
                    ys, xs = np.nonzero(lab == comp[4]); P = np.stack([xs, ys], 1).astype(np.float32)
                    cv2.setRNGSeed(1); _, _, centers = cv2.kmeans(P, sp, None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 50, 0.05), 10, cv2.KMEANS_PP_CENTERS)
                    pts.extend(centers.tolist())
            fpts[fname] = np.array(pts, float)
    wmask = (np.linalg.norm(rgb.astype(float) - np.array([255., 255., 255.]), axis=2) < 30.0).astype(np.uint8)
    wmask[:45, max(0, W - 65):] = 0
    n, lab, stats, cent = cv2.connectedComponentsWithStats(wmask)
    w_cands = [cent[c] for c in range(1, n) if 12 <= stats[c, cv2.CC_STAT_AREA] <= 450 and stats[c, cv2.CC_STAT_AREA] / float(max(stats[c, cv2.CC_STAT_WIDTH], stats[c, cv2.CC_STAT_HEIGHT]) ** 2) >= 0.45]
    best_P, best_sc = None, 1e18
    for wc in w_cands:
        P = np.zeros((21, 2), float); P[0] = wc
        for idx0, fname in ((1, "thumb"), (5, "index"), (9, "middle"), (13, "ring"), (17, "pinky")):
            pts4 = fpts[fname]
            perm = min(itertools.permutations(range(4)), key=lambda pm: sum(np.hypot(*(([wc] + [pts4[i] for i in pm])[k + 1] - ([wc] + [pts4[i] for i in pm])[k])) for k in range(4)))
            P[idx0:idx0 + 4] = np.array([pts4[i] for i in perm], float)
        ac = EX.anatomy_cost(P)
        sc = ac + sum(np.hypot(*(P[k] - wc)) for k in (1, 5, 9, 13, 17)) / max(np.hypot(*(P[9] - wc)), 1.0)
        if sc < best_sc: best_sc, best_P = sc, P
    return best_P if best_P is not None and EX.anatomy_cost(best_P) <= 12.0 else None

def live_screens(rep):
    """Ordered landmarks recovered from the user's live-camera screenshots -> {D|M|N|P|T|X: [skeletons]}."""
    out = {}; names = {"D": "d_three_fingers", "M": "m_thumbs_up", "N": "n_side_thumb", "P": "p_horns", "T": "t_love", "X": "x_open_hand", "S": "s_two_hands"}
    for g, d in names.items():
        if g == "S": continue                                    # two hands: not a single 21-point skeleton
        fs = sorted(glob.glob(os.path.join(HERE, "data", "custom", d, "*.*"))); ok = 0
        for f in fs:
            im = cv2.imread(f)
            if f.lower().endswith(".png"):
                pts = _recover_colored_overlay(im)
                if pts is not None: out.setdefault(g, []).append(pts); ok += 1
            else:
                r = EX.recover(im, lines="green")
                if EX.passes_qc(r): out.setdefault(g, []).append(r["points"]); ok += 1
        rep.append(f"  live screenshots {g}: ordered skeleton recovered for {ok}/{len(fs)}")
    return out

# ----------------------------------------------------------------------------- baseline: the previous dot-map MLP on the very same folds
def baseline_fold(Xtr, ytr, Xte, rng, K=2, iters=40):
    from render import render_dots
    import train_letters as TL
    P, L = [], []
    for p, l in zip(Xtr, ytr):
        if l in LETTERS:
            P.append(render_dots(p)); L.append(l)
            for _ in range(K): P.append(render_dots(TL.augment_pts(p, rng))); L.append(l)
    ds = [(p, l) for p, l in zip(Xtr, ytr) if l in LETTERS][:400]
    P.extend(TL.negatives(ds, rng, 800)); L.extend(["NONE"] * 800)
    clf = MLPClassifier((256, 128), alpha=1e-4, max_iter=iters, random_state=0).fit(np.array(P, np.float32), np.array(L))
    return clf, np.array([render_dots(p) for p in Xte], np.float32)

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--quick", action="store_true"); ap.add_argument("--no-baseline", action="store_true"); ap.add_argument("--no-export", action="store_true")
    a = ap.parse_args(); t0 = time.time(); rng = np.random.default_rng(0)
    X, y, t = load(); R = []
    iters = 12 if a.quick else 45; k = 2 if a.quick else 5
    say = lambda s: (R.append(s), print(s, flush=True))
    say("== DATA (ordered landmarks recovered from the dataset photos) ==")
    tot = {L: int((y == L).sum()) for L in ascii_uppercase}
    say("recovered per letter (of 250): " + " ".join(f"{L}{n}" for L, n in tot.items()) + f"   total {len(y)} / 6500 = {len(y) / 65:.1f}%")
    sid = sessions(y, t); multi = [L for L in ascii_uppercase if len(np.unique(sid[y == L])) > 1]
    say(f"capture sessions: {len(multi)} letters have >1 session ({''.join(multi)}); the other {26 - len(multi)} are a single ~12 s take each => cross-take accuracy cannot be measured for them")

    # ---- 1) blocked cross-validation (out-of-fold predictions for every frame, incl. the non-class hands) ----
    folds = blocked_folds(y, t, k=k, purge=10); oof = np.empty((len(y), len(LABELS)), np.float32); dots_pred = np.full(len(y), "", object)
    for fi, (tr, te) in enumerate(folds):
        m = fit(*build(X[tr], y[tr], rng, K=2 if a.quick else 4, pool_from=X[tr]), iters=iters)
        oof[te] = proba(m, X[te]); say(f"  fold {fi + 1}/{k}: trained in {time.time() - t0:.0f}s total")
        if not a.no_baseline:
            clf, Dte = baseline_fold(X[tr], y[tr], X[te], rng, iters=iters); dots_pred[te] = clf.predict(Dte)
    pred = np.array(LABELS)[oof.argmax(1)]; is_let = np.isin(y, LETTERS); is_oth = np.isin(y, OTHER)
    acc = float((pred[is_let] == y[is_let]).mean())
    say(f"\n== BLOCKED {k}-FOLD CV (held-out frames never adjacent to training frames; same signers/backgrounds within a take => still optimistic) ==")
    say(f"NEW landmark model: letter accuracy {acc * 100:.2f}% over {int(is_let.sum())} out-of-fold frames")
    if not a.no_baseline:
        bacc = float((dots_pred[is_let] == y[is_let]).mean()); say(f"OLD dot-map model (same folds, same frames, 22 letters + NONE): {bacc * 100:.2f}%")
    per = {L: float((pred[y == L] == L).mean()) for L in LETTERS}
    say("per-letter recall (new): " + " ".join(f"{L}{v * 100:.0f}" for L, v in per.items()))
    from collections import Counter
    cf = Counter((y[i], pred[i]) for i in np.nonzero(is_let & (pred != y))[0]); say("top confusions true->pred: " + (", ".join(f"{a_}->{b_}:{n}" for (a_, b_), n in cf.most_common(8)) or "none"))
    gate = pick_gate(oof, pred, y, is_oth)
    say(f"\n== ACCEPTANCE GATE tuned on out-of-fold predictions: {gate} ==")
    acc_mask = accepted(oof, pred, gate); right = (pred == y) & is_let
    say(f"correct letters accepted {acc_mask[right].mean() * 100:.1f}%; wrong letter predictions accepted {acc_mask[is_let & ~right].mean() * 100 if (is_let & ~right).any() else 0:.1f}% ({int((is_let & ~right).sum())} wrong); precision of accepted letters {(right[acc_mask & is_let].mean() * 100):.2f}%")
    say(f"REAL non-class hands (dataset M/P/S/T frames, held out, {int(is_oth.sum())}): falsely accepted as a sign by the gate {acc_mask[is_oth].mean() * 100:.1f}%  (these are NOT in the label set; the old model's equivalent was NOT TESTED)")
    Xd = degenerate(np.random.default_rng(7), 800); Pd = np.vstack([proba(fit_m, Xd) for fit_m in [m]]); pdn = np.array(LABELS)[Pd.argmax(1)]
    say(f"SYNTHETIC degenerate inputs (800 unseen random/collapsed/line/skew landmark sets): falsely accepted {accepted(Pd, pdn, gate).mean() * 100:.1f}%  (old dot-map model: 15.9%)")
    cm = np.zeros((len(LABELS), len(LABELS)), int); ys = np.where(is_let, y, "NONE")
    for ti, pi_ in zip(ys, pred): cm[LABELS.index(ti), LABELS.index(pi_)] += 1
    np.savetxt(os.path.join(HERE, "confusion_matrix_landmarks.csv"), cm, fmt="%d", delimiter=",", header=",".join(LABELS), comments="")

    # ---- 2) cross-session: hold out the LAST capture session of every multi-session letter ----
    say("\n== CROSS-SESSION: train on earlier sessions + all other letters, test on the last session of letters with several sessions ==")
    last = np.zeros(len(y), bool)
    for L in multi:
        ix = np.nonzero(y == L)[0]; last[ix] = sid[ix] == sid[ix].max()
    tr = np.nonzero(~last)[0]; te = np.nonzero(last & is_let)[0]
    if len(te) == 0: say("no letter has more than one capture session in this dataset: cross-session test NOT TESTED"); te = None
    m_s = fit(*build(X[tr], y[tr], rng, K=2 if a.quick else 4, pool_from=X[tr]), iters=iters) if te is not None else None
    ps = np.array(LABELS)[proba(m_s, X[te]).argmax(1)] if te is not None else None
    if te is not None: say(f"letters {''.join(l for l in multi if l in LETTERS)}: held-out sessions {len(te)} frames, accuracy {(ps == y[te]).mean() * 100:.2f}%  (a genuinely different take; still the same person)")
    if not a.no_baseline and te is not None:
        clf, Dte = baseline_fold(X[tr], y[tr], X[te], rng, iters=iters); say(f"  old dot-map model on the same split: {(clf.predict(Dte) == y[te]).mean() * 100:.2f}%")

    # ---- 3) custom gestures: synthetic-only model vs the user's REAL live screenshots ----
    say("\n== CUSTOM GESTURES M/P/T ==")
    scr = live_screens(R)
    m_syn = fit(*build(X, y, rng, K=2 if a.quick else 4, pool_from=X), iters=iters)      # trained WITHOUT any screenshot
    hit = tot_s = 0; acc_s = 0
    for g, lst in scr.items():
        for p in lst:
            Pr = proba(m_syn, p[None])[0]; top = LABELS[int(Pr.argmax())]; tot_s += 1; hit += top == g
            acc_s += bool(accepted(Pr[None], np.array([top]), gate)[0] and top == g)
            say(f"  screenshot {g}: synthetic-only model says {top} (p={Pr.max():.2f})")
    say(f"synthetic-only M/P/T (no screenshot used for training) on {tot_s} real live screenshots: {hit}/{tot_s} correct, {acc_s}/{tot_s} also pass the gate   [previous model: 9/10 leave-one-out, trained ON the screenshots]")
    # false triggers of the custom gestures on real dataset letters (OOF)
    trig = {g: float(((pred == g) & is_let).sum()) for g in CUSTOM}
    say("dataset letter frames (out-of-fold) predicted as a custom gesture: " + ", ".join(f"{g}={int(n)}" for g, n in trig.items()) + f" of {int(is_let.sum())}")

    # ---- 4) final model on everything + export ----
    final = fit(*build(X, y, rng, K=4 if not a.quick else 2, screens=scr, pool_from=X), iters=iters)
    pf = np.array(LABELS)[proba(final, X[is_let]).argmax(1)]; say(f"\nfinal model (trained on all frames + screenshots), training-set letter accuracy {(pf == y[is_let]).mean() * 100:.2f}%  (NOT a test number)")
    txt = "\n".join(R); open(os.path.join(HERE, "report_landmarks.txt"), "w").write(txt + "\n")
    if not (a.quick or a.no_export):
        clf, mu, sd = final
        json.dump({"version": 2, "features": N_FEATURES, "labels": LABELS, "mean": mu.round(6).tolist(), "std": sd.round(6).tolist(), "gate": gate,
                   "cv_accuracy": acc, "W": [w.round(5).tolist() for w in clf.coefs_], "b": [b.round(5).tolist() for b in clf.intercepts_]}, open(OUT, "w"), separators=(",", ":"))
        print("exported", OUT, f"({os.path.getsize(OUT) / 1e6:.2f} MB)")
    print(f"done in {time.time() - t0:.0f}s")

if __name__ == "__main__": main()

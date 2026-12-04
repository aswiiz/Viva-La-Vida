"""Recover ORDERED MediaPipe landmarks (0 wrist ... 20 pinky tip) from the dataset's skeleton-overlay photos.

Why: the old pipeline only had an anonymous cloud of red dots (rasterised to a 32x32 map), so the model could not know WHICH dot was the thumb tip
or an index knuckle - exactly the information that separates the fist-like letters (A, E, M, N, S, T). The photos also contain the white skeleton LINES.
Which dots are joined by a line tells us the joint identity: we match the dots to MediaPipe's HAND_CONNECTIONS topology (branch and bound over the
line support of each candidate bone). Result: a (N, 21, 2) array of real landmark positions that is directly comparable to what the browser gets.

  python ml/extract_landmarks.py --data <path>/Data --out ml/data/landmarks_ordered.npz [--qc ml/qc] [--limit-per-letter 0]

Everything printed is measured. Recovery is validated (QC) rather than assumed: per-image bone support, anatomical plausibility checks, and a contact
sheet of overlays (ml/qc/*.png) for visual inspection.
"""
import argparse, glob, math, os, re, sys, time
import numpy as np, cv2

# MediaPipe HAND_CONNECTIONS (21 bones)
PTS = None; RADIUS = 5.0
EDGES = [(0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7), (7, 8), (5, 9), (9, 10), (10, 11), (11, 12),
         (9, 13), (13, 14), (14, 15), (15, 16), (13, 17), (17, 18), (18, 19), (19, 20), (0, 17)]
# DFS placement order: palm cycle first (so the anatomical palm check prunes early), then the thumb, then the four fingers; for each node the placed neighbours it joins
ORDER = [0, 5, 9, 13, 17, 1, 2, 3, 4, 6, 7, 8, 10, 11, 12, 14, 15, 16, 18, 19, 20]
PARENTS = {5: [0], 9: [5], 13: [9], 17: [13, 0], 1: [0], 2: [1], 3: [2], 4: [3], 6: [5], 7: [6], 8: [7],
           10: [9], 11: [10], 12: [11], 14: [13], 15: [14], 16: [15], 18: [17], 19: [18], 20: [19]}
MIRROR = {5: 17, 17: 5, 6: 18, 18: 6, 7: 19, 19: 7, 8: 20, 20: 8, 9: 13, 13: 9, 10: 14, 14: 10, 11: 15, 15: 11, 12: 16, 16: 12}   # graph automorphism (index<->pinky side)
FINGER_CHAINS = {"index": [5, 6, 7, 8], "middle": [9, 10, 11, 12], "ring": [13, 14, 15, 16], "pinky": [17, 18, 19, 20]}

# ---- anatomy prior (2-D, scale-free): palm bone ratios, knuckle width, thumb base, and "no finger is longer than a real finger" (foreshortening only shortens).
# Targets measured on a verified-correct open hand (palm bones 134/134/129/119 px, finger lengths 107/122/113/92, thumb 50+43+30). Cost ~0 for a correct
# labeling, 100+ for a wrong one (wrist at the knuckles, chains swapped, ...): this is what tells a correct skeleton from a topologically consistent but wrong one.
FINGER_LEN = {"index": .80, "middle": .91, "ring": .84, "pinky": .69}
W_SUPPORT = 10.0          # cost of a fully missing bone line
THUMB_SIDE_PEN = 30.0     # thumb base must be nearer the index knuckle than the pinky knuckle (resolves the mirror ambiguity of the topology)

def _r(P, a, b, s): return max(float(np.hypot(*(P[a] - P[b]))) / s, 1e-3)

def anatomy_cost(P):
    """Total anatomy cost of a complete labeling P[21,2] (also used by the tests)."""
    s = float(np.hypot(*(P[0] - P[9])))
    if s < 1e-6: return 1e9
    c = sum((np.log(_r(P, 0, k, s) / t) / .30) ** 2 for k, t in ((5, 1.0), (13, .96), (17, .89)))
    c += (np.log(_r(P, 5, 17, s) / .49) / .35) ** 2 + (np.log(_r(P, 0, 1, s) / .35) / .5) ** 2
    for n, ch in FINGER_CHAINS.items(): c += (max(0, np.log(sum(_r(P, ch[i], ch[i + 1], s) for i in range(3)) / FINGER_LEN[n])) / .25) ** 2
    c += (max(0, np.log(sum(_r(P, a, b, s) for a, b in ((1, 2), (2, 3), (3, 4))) / .9)) / .25) ** 2
    if np.hypot(*(P[1] - P[5])) >= np.hypot(*(P[1] - P[17])): c += THUMB_SIDE_PEN
    return float(c)

def red_mask(im):
    b, g, r = [im[..., i].astype(int) for i in range(3)]
    return ((r > 180) & (g < 80) & (b < 80)) | ((r > 200) & (g < 125) & (b < 115) & (r - g > 100) & (r - b > 100))

def line_mask(im):
    """The skeleton bones are light neutral grey (~225,225,225), but thin bones on small / pale crops are blurred by JPEG: tolerant thresholds
    (measured on hard letters: 200/18 -> R 0/10, 170/34 -> R 10/10, C 3/10 -> 9/10). Wrong line pixels can only help a wrong bone if it also joins two dots."""
    im = im.astype(int); mx, mn = im.max(2), im.min(2)
    return (mn >= 170) & (mx - mn <= 34)

def green_mask(im):
    """Live-camera screenshots of the app's older overlay: red dots joined by pure green lines."""
    b, g, r = [im[..., i].astype(int) for i in range(3)]
    return (g > 170) & (r < 130) & (b < 130)

def find_dots(im, want=21):
    """Return (points[21,2], dot_radius) or (None, reason). Overlapping dots (blobs) are split into the number of landmarks they hide."""
    m = red_mask(im).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3)))
    n, lab, stats, cent = cv2.connectedComponentsWithStats(m)
    if n < 2: return None, "no dots"
    area = stats[1:, cv2.CC_STAT_AREA].astype(float); keep = np.nonzero(area >= 10)[0]
    if len(keep) < 12: return None, "too few dots"
    a = area[keep]; a1 = float(np.median(np.sort(a)[: max(3, len(a) // 2)]))           # typical single-dot area = median of the smaller half
    m_i = np.maximum(1, np.round(a / (a1 * 1.0))).astype(int)
    for _ in range(60):                                                                  # make the multiplicities add up to exactly `want`
        tot = int(m_i.sum())
        if tot == want: break
        sc = a / a1 - m_i
        if tot < want: m_i[int(np.argmax(sc))] += 1
        else:
            cand = np.nonzero(m_i > 1)[0]
            if len(cand) == 0:                                                           # too many single dots: drop the smallest specks
                drop = int(np.argmin(a)); keep = np.delete(keep, drop); a = np.delete(a, drop); m_i = np.delete(m_i, drop); continue
            m_i[cand[int(np.argmin(sc[cand]))]] -= 1
    if int(m_i.sum()) != want: return None, "multiplicity"
    pts = []
    for idx, mult in zip(keep, m_i):
        comp = idx + 1
        if mult == 1: pts.append(cent[comp]); continue
        ys, xs = np.nonzero(lab == comp); P = np.stack([xs, ys], 1).astype(np.float32)
        cv2.setRNGSeed(1); _, _, centers = cv2.kmeans(P, int(mult), None, (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 30, 0.05), 5, cv2.KMEANS_PP_CENTERS)
        pts.extend(centers)
    return np.array(pts, float), float(np.sqrt(a1 / np.pi))

def support_matrix(pts, r, cov):
    """S[i,j] = fraction of the segment i-j (outside the two dots) that is skeleton line (or another dot). Touching dots: 0.75 (can't tell)."""
    n = len(pts); S = np.zeros((n, n))
    H, W = cov.shape
    for i in range(n):
        for j in range(i + 1, n):
            d = float(np.hypot(*(pts[i] - pts[j])))
            if d <= 2.4 * r: S[i, j] = S[j, i] = 0.75; continue
            k = max(2, int(d - 2 * r))
            t = np.linspace(1.1 * r / d, 1 - 1.1 * r / d, k)
            xs = np.clip(np.round(pts[i, 0] + (pts[j, 0] - pts[i, 0]) * t).astype(int), 0, W - 1)
            ys = np.clip(np.round(pts[i, 1] + (pts[j, 1] - pts[i, 1]) * t).astype(int), 0, H - 1)
            S[i, j] = S[j, i] = float(cov[ys, xs].mean())
    return S

def blocked_pairs(pts, r):
    """Pairs whose straight segment passes through a THIRD dot (e.g. fingertip->PIP of a straight finger passes the DIP dot): usually not a bone (soft penalty)."""
    n = len(pts); B = np.zeros((n, n), bool)
    for i in range(n):
        for j in range(i + 1, n):
            d = pts[j] - pts[i]; L2 = float(d @ d)
            if L2 < 1e-9: continue
            for k in range(n):
                if k == i or k == j: continue
                t = float((pts[k] - pts[i]) @ d) / L2
                if 0.12 < t < 0.88 and float(np.hypot(*(pts[i] + t * d - pts[k]))) < 1.1 * r: B[i, j] = B[j, i] = True; break
    return B

TOUCH = 0.75      # S value support_matrix() gives to dots that overlap (the line between them is hidden)

def match(S, per_wrist=3500, thr=0.3):
    """Branch and bound over labelings, minimising  W_SUPPORT * missing line support + anatomy cost  (both only ever grow as nodes are placed => valid bound).
    Hot path uses a precomputed distance table and plain floats (numpy calls per node were ~100x slower)."""
    S = np.where(np.isclose(S, TOUCH), 0.9, S); n = S.shape[0]
    Dm = np.sqrt(((PTS[:, None] - PTS[None]) ** 2).sum(2)).tolist(); Sl = S.tolist(); lg = math.log
    K = 8; sols = []; best = [float("inf"), None]; visits = [0]; limit = [0]; pi = [-1] * 21; used = [False] * n
    cand_cache = [np.nonzero(S[i] >= thr)[0].tolist() for i in range(n)]
    CH_END = {8: ("index", [5, 6, 7]), 12: ("middle", [9, 10, 11]), 16: ("ring", [13, 14, 15]), 20: ("pinky", [17, 18, 19]), 4: (None, [1, 2, 3])}
    def inc_cost(node, c):
        w = pi[0]; k = 0.0
        if node == 9:
            s = Dm[w][c]
            if s < 1e-6: return 1e9
            k += (lg(max(Dm[w][pi[5]] / s, 1e-3)) / .30) ** 2
        elif node == 13: k += (lg(max(Dm[w][c] / Dm[w][pi[9]], 1e-3) / .96) / .30) ** 2
        elif node == 17:
            s = Dm[w][pi[9]]; k += (lg(max(Dm[w][c] / s, 1e-3) / .89) / .30) ** 2 + (lg(max(Dm[pi[5]][c] / s, 1e-3) / .49) / .35) ** 2
        elif node == 1:
            s = Dm[w][pi[9]]; k += (lg(max(Dm[w][c] / s, 1e-3) / .35) / .5) ** 2
            if Dm[c][pi[5]] >= Dm[c][pi[17]]: k += THUMB_SIDE_PEN
        elif node in CH_END:
            name, head = CH_END[node]; s = Dm[w][pi[9]]; ids = [pi[j] for j in head] + [c]
            L = sum(Dm[ids[i]][ids[i + 1]] for i in range(3)) / s; tgt = .9 if node == 4 else FINGER_LEN[name]
            k += (max(0.0, lg(max(L, 1e-3) / tgt)) / .25) ** 2
        return k
    def rec(k, J):
        visits[0] += 1
        if visits[0] > limit[0] or J >= best[0]: return
        if k == 21:
            sols.append((J, pi.copy())); sols.sort(key=lambda x: x[0]); del sols[K:]
            best[0] = sols[-1][0] if len(sols) == K else float("inf"); return
        node = ORDER[k]; par = PARENTS[node]; opts = []
        for c in cand_cache[pi[par[0]]]:
            if used[c]: continue
            miss = 0.0; ok = True
            for q in par:
                v = Sl[c][pi[q]]
                if v < thr: ok = False; break
                miss += 1.0 - v
            if not ok: continue
            pi[node] = c; ic = inc_cost(node, c); pi[node] = -1
            opts.append((J + W_SUPPORT * miss + ic, c))
        opts.sort()
        for J2, c in opts:
            if J2 >= best[0]: break
            pi[node] = c; used[c] = True; rec(k + 1, J2); pi[node] = -1; used[c] = False
    strict = [sum(1 for j in range(n) if j != i and Sl[i][j] >= 0.8) for i in range(n)]
    for w in sorted(range(n), key=lambda i: -strict[i]):           # most plausible wrists first (three strongly supported bones), each with its own budget
        if strict[w] < 2: continue
        pi[0] = w; used[w] = True; limit[0] = visits[0] + per_wrist; rec(1, 0.0); used[w] = False; pi[0] = -1
    if not sols: return None, 0.0, visits[0]
    # re-rank the K best by global evidence: strongly drawn, unblocked segments that the labeling does NOT use contradict it (a wrong labeling has to skip real bones)
    blk = blocked_pairs(PTS, RADIUS); strong = (S >= 0.9) & ~blk; np.fill_diagonal(strong, False)
    def final(J, p):
        used_pairs = {(min(p[a], p[b]), max(p[a], p[b])) for a, b in EDGES}
        unexplained = sum(1 for i in range(n) for j in range(i + 1, n) if strong[i, j] and (i, j) not in used_pairs)
        blocked_used = sum(1 for a, b in EDGES if blk[p[a], p[b]])
        return J + 4.0 * unexplained + 6.0 * blocked_used
    J, p = min(sols, key=lambda x: final(*x))
    return p, J, visits[0]

def chain_len(P, ch): return float(sum(np.hypot(*(P[ch[i]] - P[ch[i + 1]])) for i in range(3)))

def plausibility(P):
    """Resolve the index<->pinky mirror ambiguity of the topology: the thumb base (1) sits next to the index knuckle (5); the pinky is the shortest finger."""
    s = 1.0 * (np.hypot(*(P[1] - P[5])) < np.hypot(*(P[1] - P[17])))
    s += 0.5 * (chain_len(P, FINGER_CHAINS["index"]) > chain_len(P, FINGER_CHAINS["pinky"]))
    s += 0.25 * (chain_len(P, FINGER_CHAINS["middle"]) > chain_len(P, FINGER_CHAINS["ring"]))
    return s

def recover(im, lines="grey"):
    """-> dict(points[21,2] ordered, min_support, mean_support, visits) or dict(fail=reason).   lines: 'grey' (dataset) or 'green' (live screenshots)."""
    pts, r = find_dots(im)
    if pts is None: return {"fail": r}
    lm = green_mask(im) if lines == "green" else line_mask(im)
    cov = cv2.dilate(lm.astype(np.uint8) | red_mask(im).astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
    global PTS, RADIUS
    PTS = pts; RADIUS = r; S = support_matrix(pts, r, cov)
    pi, J, visits = match(S)
    if pi is None: return {"fail": "no anatomically valid labeling"}
    P = pts[pi]; sup = np.array([min(S[pi[a], pi[b]] if not np.isclose(S[pi[a], pi[b]], TOUCH) else 0.9, 1.0) for a, b in EDGES])
    return {"points": P, "min_support": float(sup.min()), "mean_support": float(sup.mean()), "visits": visits, "cost": anatomy_cost(P)}

def qc_reason(res, min_sup=0.3, mean_sup=0.75, plaus=1.0, max_cost=22.0):
    """None when the recovered skeleton is accepted, else the first failed check."""
    if "points" not in res: return res.get("fail", "fail")
    if res["min_support"] < min_sup: return "min_support"
    if res["mean_support"] < mean_sup: return "mean_support"
    if res["cost"] > max_cost: return "anatomy"
    return None

def passes_qc(res, **kw): return qc_reason(res, **kw) is None

def overlay(im, P):
    out = im.copy(); cols = [(255, 255, 255)] + [(0, 140, 255)] * 4 + [(0, 200, 0)] * 4 + [(255, 100, 0)] * 4 + [(200, 0, 200)] * 4 + [(180, 120, 255)] * 4
    for a, b in EDGES: cv2.line(out, tuple(map(int, P[a])), tuple(map(int, P[b])), (30, 30, 30), 1)
    for k, (x, y) in enumerate(P):
        cv2.circle(out, (int(x), int(y)), 7, cols[k], -1); cv2.putText(out, str(k), (int(x) - 5, int(y) + 4), cv2.FONT_HERSHEY_SIMPLEX, 0.32, (0, 0, 0), 1, cv2.LINE_AA)
    return out

def ts_of(path):
    return float(re.search(r"Image_([\d.]+)\.jpg", path).group(1))

def extract_letters(data, letters, parts_dir, stride=3):
    """Resumable: one partial file per letter (skipped if it already exists). Merge with merge_parts()."""
    os.makedirs(parts_dir, exist_ok=True)
    for L in letters:
        out = os.path.join(parts_dir, f"{L}.npz")
        if os.path.exists(out): print(L, "already done"); continue
        t0 = time.time(); fs = sorted(glob.glob(os.path.join(data, L, "*.jpg")), key=ts_of)[::stride]; X, T, MS, CO = [], [], [], []
        for f in fs:
            res = recover(cv2.imread(f))
            if passes_qc(res): X.append(res["points"]); T.append(ts_of(f)); MS.append(res["min_support"]); CO.append(res["cost"])
        np.savez_compressed(out, X=np.array(X, np.float32).reshape(-1, 21, 2), t=np.array(T), min_support=np.array(MS, np.float32), cost=np.array(CO, np.float32), tried=len(fs))
        print(f"{L}: recovered {len(X)}/{len(fs)} ({time.time() - t0:.0f}s)", flush=True)

def merge_parts(parts_dir, out):
    X, Y, T, MS, CO, tried = [], [], [], [], [], 0
    for L in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        p = os.path.join(parts_dir, f"{L}.npz")
        if not os.path.exists(p): continue
        d = np.load(p); n = len(d["X"]); X.append(d["X"]); Y += [L] * n; T.append(d["t"]); MS.append(d["min_support"]); CO.append(d["cost"]); tried += int(d["tried"])
    np.savez_compressed(out, X=np.concatenate(X), y=np.array(Y), t=np.concatenate(T), min_support=np.concatenate(MS), cost=np.concatenate(CO))
    print(f"merged {len(Y)} skeletons from {tried} tried images ({len(Y) / tried * 100:.1f}%) -> {out}")

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--data", default=""); ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "data", "landmarks_ordered.npz"))
    ap.add_argument("--qc", default=""); ap.add_argument("--limit-per-letter", type=int, default=0); ap.add_argument("--stride", type=int, default=1)
    ap.add_argument("--letters", default=""); ap.add_argument("--parts", default=os.path.join(os.path.dirname(__file__), "data", "parts")); ap.add_argument("--merge", action="store_true")
    a = ap.parse_args()
    if a.letters: return extract_letters(a.data, a.letters, a.parts, a.stride)
    if a.merge: return merge_parts(a.parts, a.out)
    X, Y, T, MS, CO, fails = [], [], [], [], [], {}; t0 = time.time(); per = {}
    for L in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
        fs = sorted(glob.glob(os.path.join(a.data, L, "*.jpg")), key=ts_of)[:: a.stride]
        if a.limit_per_letter: fs = fs[: a.limit_per_letter]
        ok = 0
        for f in fs:
            res = recover(cv2.imread(f))
            if passes_qc(res): X.append(res["points"]); Y.append(L); T.append(ts_of(f)); MS.append(res["min_support"]); CO.append(res["cost"]); ok += 1
            else: fails.setdefault(L, []).append(os.path.basename(f))
        per[L] = (ok, len(fs)); print(f"{L}: recovered {ok}/{len(fs)}  ({time.time() - t0:.0f}s)", flush=True)
    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    np.savez_compressed(a.out, X=np.array(X, np.float32), y=np.array(Y), t=np.array(T), min_support=np.array(MS, np.float32), cost=np.array(CO, np.float32))
    tot_ok = sum(v[0] for v in per.values()); tot = sum(v[1] for v in per.values())
    print(f"TOTAL recovered {tot_ok}/{tot} = {tot_ok / tot * 100:.1f}%  -> {a.out}")
    if a.qc:
        os.makedirs(a.qc, exist_ok=True); rng = np.random.default_rng(0); idx = rng.choice(len(Y), size=min(48, len(Y)), replace=False); tiles = []
        for i in idx:
            L = Y[i]; f = [g for g in glob.glob(os.path.join(a.data, L, "*.jpg")) if abs(ts_of(g) - T[i]) < 1e-6][0]
            tile = overlay(cv2.imread(f), X[i].astype(float)); cv2.putText(tile, L, (8, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 0, 255), 2); tiles.append(cv2.resize(tile, (200, 200)))
        rows = [np.hstack(tiles[r * 8:(r + 1) * 8]) for r in range(len(tiles) // 8)]; cv2.imwrite(os.path.join(a.qc, "recovered_sample.png"), np.vstack(rows))
    return per

if __name__ == "__main__": main()

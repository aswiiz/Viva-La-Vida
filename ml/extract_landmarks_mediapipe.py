"""Run Google MediaPipe HandLandmarker over a RAW photo dataset (e.g. Kaggle grassknoted/asl-alphabet) -> ordered landmarks for train_landmarks.py.

Run this on YOUR machine (needs internet for the dataset and Google's model file):
  pip install mediapipe opencv-python kagglehub numpy
  python ml/extract_landmarks_mediapipe.py                      # downloads the dataset via kagglehub, ~600 images per letter
  python ml/extract_landmarks_mediapipe.py --per-class 1500 --dataset <folder with A/ B/ ... subfolders>
Output: ml/data/landmarks_ordered.npz  (X: N x 21 x 2 isotropic pixel coords, y: letter, t: image number = capture order, score: handedness confidence)
These are the same numbers the browser gets from HandLandmarker, so no recovery heuristics are involved. Then:  python ml/train_landmarks.py
"""
import argparse, glob, os, re, sys, time, urllib.request
import numpy as np, cv2

MODEL_URL = "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task"
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"

def find_class_dirs(root):
    """Find folders named A..Z anywhere under root (the Kaggle zip nests them: asl_alphabet_train/asl_alphabet_train/A/...)."""
    out = {}
    for dp, dn, _ in os.walk(root):
        for d in dn:
            if d in LETTERS and len(d) == 1 and d not in out: out[d] = os.path.join(dp, d)
    return out

def image_no(path):
    m = re.search(r"(\d+)\.\w+$", os.path.basename(path)); return int(m.group(1)) if m else 0

def extract(class_dirs, detect, per_class=600, log=print):
    """detect(rgb_image) -> (21x2 float array in pixels, score) or None. Evenly spaced subsample per letter (keeps capture order for blocked CV)."""
    X, Y, T, S = [], [], [], []; stats = {}
    for L in LETTERS:
        if L not in class_dirs: continue
        fs = sorted(glob.glob(os.path.join(class_dirs[L], "*.*")), key=image_no)
        fs = fs[:: max(1, len(fs) // per_class)][:per_class]; ok = 0
        for f in fs:
            im = cv2.imread(f)
            if im is None: continue
            r = detect(cv2.cvtColor(im, cv2.COLOR_BGR2RGB))
            if r is None: continue
            X.append(r[0]); Y.append(L); T.append(image_no(f)); S.append(r[1]); ok += 1
        stats[L] = (ok, len(fs)); log(f"{L}: hand found in {ok}/{len(fs)}")
    return np.array(X, np.float32), np.array(Y), np.array(T, float), np.array(S, np.float32), stats

def make_detector(model_path):
    import mediapipe as mp
    from mediapipe.tasks import python as mpt
    from mediapipe.tasks.python import vision
    lm = vision.HandLandmarker.create_from_options(vision.HandLandmarkerOptions(
        base_options=mpt.BaseOptions(model_asset_path=model_path), running_mode=vision.RunningMode.IMAGE, num_hands=1,
        min_hand_detection_confidence=0.3, min_hand_presence_confidence=0.3))
    def detect(rgb):
        res = lm.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=np.ascontiguousarray(rgb)))
        if not res.hand_landmarks: return None
        h, w = rgb.shape[:2]
        return np.array([[p.x * w, p.y * h] for p in res.hand_landmarks[0]], float), float(res.handedness[0][0].score)   # isotropic pixels, like the browser path
    return detect

def main():
    ap = argparse.ArgumentParser(); ap.add_argument("--dataset", default=""); ap.add_argument("--model", default=os.path.join(os.path.dirname(__file__), "data", "hand_landmarker.task"))
    ap.add_argument("--per-class", type=int, default=600); ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "data", "landmarks_ordered.npz"))
    a = ap.parse_args()
    root = a.dataset
    if not root:
        import kagglehub; root = kagglehub.dataset_download("grassknoted/asl-alphabet"); print("dataset at", root)
    if not os.path.exists(a.model):
        os.makedirs(os.path.dirname(a.model), exist_ok=True); print("downloading hand_landmarker.task ..."); urllib.request.urlretrieve(MODEL_URL, a.model)
    dirs = find_class_dirs(root)
    if len(dirs) < 26: sys.exit(f"found only {len(dirs)} letter folders under {root}")
    t0 = time.time(); X, y, t, s, stats = extract(dirs, make_detector(a.model), a.per_class)
    os.makedirs(os.path.dirname(a.out), exist_ok=True); np.savez_compressed(a.out, X=X, y=y, t=t, score=s)
    print(f"saved {len(y)} skeletons ({len(y) / sum(v[1] for v in stats.values()) * 100:.1f}% of images had a detected hand) in {time.time() - t0:.0f}s -> {a.out}")

if __name__ == "__main__": main()

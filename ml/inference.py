"""Server-side inference for the Viva-La-Vida 19-sign model (viva19_model.joblib, trained by train_viva19.py).

predict_hands(hands)      hands = 1-2 hands, each 21 landmarks [x, y] in PIXELS of the mirrored (selfie) frame, y down
predict_features(values)  values = the 84 numbers produced by ml.viva19.features84
Returns {"sign_id", "sign_name", "word", "emoji", "confidence"}; sign_id "none" means "not one of the 19 signs".
"""
from pathlib import Path
import json

import numpy as np
import joblib

from .viva19 import features84

_BASE = Path(__file__).resolve().parent
_MODEL = _LABELS = None


def _load():
    global _MODEL, _LABELS
    if _MODEL is None:
        _MODEL = joblib.load(_BASE / "viva19_model.joblib")
        _LABELS = {i["id"]: i for i in json.loads((_BASE / "labels.json").read_text(encoding="utf-8"))}
    return _MODEL, _LABELS


def _predict(row, two_hands):
    model, labels = _load()
    p = model.predict_proba(row.reshape(1, 84))[0].copy()
    classes = list(model.classes_)
    if not two_hands and "both_palm" in classes:        # one hand can never be the two-hand sign
        p[classes.index("both_palm")] = 0.0
        p /= p.sum()
    k = int(np.argmax(p)); sid = str(classes[k]); lab = labels[sid]
    return {"sign_id": sid, "sign_name": lab["sign_name"], "word": lab["word"], "emoji": lab["sign_emoji"], "confidence": float(p[k])}


def predict_features(features):
    if not isinstance(features, (list, tuple)) or len(features) != 84:
        raise ValueError("Expected exactly 84 landmark values.")
    try:
        row = np.asarray(features, dtype=np.float32)
    except (TypeError, ValueError):
        raise ValueError("Landmark features must be numeric.")
    if not np.isfinite(row).all():
        raise ValueError("Landmark features must be finite numbers.")
    return _predict(row, two_hands=bool(np.any(row[42:])))


def predict_hands(hands):
    if not isinstance(hands, (list, tuple)) or not 1 <= len(hands) <= 2:
        raise ValueError("Send 1 or 2 hands.")
    arrs = []
    for h in hands:
        try:
            a = np.asarray(h, dtype=np.float64)
        except (TypeError, ValueError):
            raise ValueError("Landmarks must be numeric.")
        if a.ndim != 2 or a.shape[0] != 21 or a.shape[1] not in (2, 3):
            raise ValueError("Each hand needs 21 landmarks of [x, y].")
        if not np.isfinite(a).all():
            raise ValueError("Landmarks must be finite numbers.")
        arrs.append(a[:, :2])
    return _predict(features84(arrs), two_hands=len(arrs) == 2)

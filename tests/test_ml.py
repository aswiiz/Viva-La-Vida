"""ML pipeline tests (need numpy, opencv-python, scipy, scikit-learn: pip install -r ml/requirements-ml.txt). Synthetic where stated."""
import sys, unittest, tempfile, os
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent; sys.path.insert(0, str(ROOT / "ml"))
try:
    import numpy as np, cv2
    import train_letters as T
    from render import render_dots
    HAVE = True
except Exception as e:           # pragma: no cover
    HAVE = False; WHY = str(e)

def hand(rng):                    # SYNTHETIC 21-point "hand" cloud
    return np.concatenate([rng.uniform([0, 0], [1, 1], (21, 2))])

@unittest.skipUnless(HAVE, "ML dependencies not installed")
class Renderer(unittest.TestCase):
    def test_translation_and_scale_invariance(self):
        rng = np.random.default_rng(1); p = hand(rng)
        a = render_dots(p); b = render_dots(p * 7.5 + [300, -40]); self.assertLess(np.abs(a - b).max(), 1e-5)

    def test_mirror_gives_mirrored_map(self):
        rng = np.random.default_rng(2); p = hand(rng); q = p.copy(); q[:, 0] = -q[:, 0]
        a = render_dots(p).reshape(32, 32); b = render_dots(q).reshape(32, 32); self.assertLess(np.abs(a[:, ::-1] - b).max(), 0.02)

    def test_output_range_and_shape(self):
        m = render_dots(hand(np.random.default_rng(3))); self.assertEqual(m.shape, (1024,)); self.assertTrue(0 <= m.min() and m.max() <= 1.0001)

@unittest.skipUnless(HAVE, "ML dependencies not installed")
class Masks(unittest.TestCase):
    def test_red_mask_accepts_dots_rejects_lines_skin_and_wall(self):
        im = np.zeros((4, 1, 3), np.uint8); im[0, 0] = (0, 0, 255); im[1, 0] = (75, 95, 255)      # BGR: pure red, salmon
        im[2, 0] = (0, 255, 0); im[3, 0] = (120, 150, 200)                                          # green line, skin tone
        self.assertEqual(T.red_mask(im)[:, 0].tolist(), [True, True, False, False])

    def test_dot_radius_normalisation_makes_big_and_small_dots_equivalent(self):
        """SYNTHETIC: the same 21 landmark positions drawn with small and large dots (screen photo) must give nearly the same map as render_dots()."""
        rng = np.random.default_rng(4); base = hand(rng); ref = render_dots(base); maps = []
        for scale, radius in ((420, 9), (400, 6), (900, 30)):
            img = np.full((int(scale * 1.4), int(scale * 1.4), 3), 200, np.uint8); pts = base * scale + scale * 0.2
            for x, y in pts: cv2.circle(img, (int(x), int(y)), radius, (0, 0, 255), -1)
            with tempfile.TemporaryDirectory() as d:
                f = os.path.join(d, "x.png"); cv2.imwrite(f, img); maps.append(T.raster(T.pixels_from_image(f)))
        for m in maps: self.assertLess(np.linalg.norm(m - ref) / np.linalg.norm(ref), 0.25)

@unittest.skipUnless(HAVE, "ML dependencies not installed")
class Gate(unittest.TestCase):
    def test_gate_statistics(self):
        P = np.array([[1, 0, 0, 0], [.25, .25, .25, .25], [.6, .3, .1, 0]]); p1, mg, ent = T.gate_stats(P + 1e-12)
        self.assertAlmostEqual(ent[0], 0, places=3); self.assertAlmostEqual(ent[1], 1, places=3); self.assertAlmostEqual(mg[2], .3, places=3); self.assertAlmostEqual(p1[2], .6, places=3)

    def test_synthetic_negatives_are_valid_maps(self):
        X = T.synthetic_negatives(np.random.default_rng(0), 40); self.assertEqual(X.shape, (40, 1024)); self.assertTrue(np.isfinite(X).all())

@unittest.skipUnless(HAVE, "ML dependencies not installed")
class Report(unittest.TestCase):
    def test_audit_artifacts_exist_and_confusion_matrix_is_26x26(self):
        cm = np.loadtxt(ROOT / "ml" / "confusion_matrix.csv", delimiter=",", skiprows=1); self.assertEqual(cm.shape, (26, 26))
        self.assertGreater(np.trace(cm) / cm.sum(), 0.9)
        rep = (ROOT / "ml" / "report.txt").read_text(); self.assertIn("SYNTHETIC", rep); self.assertIn("NOT TESTED", rep)

    def test_custom_gestures_are_the_documented_slots(self):
        self.assertEqual(T.CUSTOM, {"M": "m_thumbs_up", "P": "p_horns", "T": "t_love"}); self.assertNotIn("S", T.LABELS); self.assertIn("NONE", T.LABELS); self.assertEqual(len(T.LABELS), 26)

if __name__ == "__main__":
    unittest.main()

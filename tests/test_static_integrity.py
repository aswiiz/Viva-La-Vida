"""Django-free integrity checks (the sandbox used for development could not install Django, so these run anywhere with plain Python):
URL names, template tags, static references, JS import/exports, sign tables, model file shape, security-sensitive patterns.
    python -m unittest discover -s tests -p "test_*.py" -v"""
import ast, json, re, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "translator"; STATIC = APP / "static" / "translator"; JS = STATIC / "js"; TPL = APP / "templates" / "translator"
read = lambda p: Path(p).read_text(encoding="utf-8")


class Backend(unittest.TestCase):
    def test_all_python_parses_and_has_no_unused_imports(self):
        for f in ROOT.glob("**/*.py"):
            rel = f.relative_to(ROOT).as_posix()
            if "__pycache__" in f.parts or rel.startswith(("ml/", "tests/")): continue
            src = read(f); tree = ast.parse(src, rel)
            if f.name in ("settings.py", "__init__.py"): continue
            for node in ast.walk(tree):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    for a in node.names:
                        nm = (a.asname or a.name).split(".")[0]
                        if nm != "*": self.assertGreater(len(re.findall(rf"\b{re.escape(nm)}\b", src)), 1, f"unused import {nm} in {rel}")

    def test_url_names_used_in_templates_and_views_exist(self):
        urls = read(APP / "urls.py"); defined = set(re.findall(r'name="(\w+)"', urls))
        used = set()
        for f in TPL.glob("*.html"): used |= set(re.findall(r"{%\s*url\s+'(\w+)'", read(f)))
        for f in [APP / "views.py", APP / "tests.py"]: used |= set(re.findall(r'(?:reverse|redirect|reverse_lazy)\("(\w+)"', read(f)))
        self.assertEqual(sorted(used - defined), [], "URL names used but not defined")
        views = set(re.findall(r"views\.(\w+)", urls)); src = read(APP / "views.py")
        for v in views: self.assertTrue(re.search(rf"(def|class) {v}\b", src), f"view {v} missing")

    def test_models_match_migration(self):
        m, mig = read(APP / "models.py"), read(APP / "migrations" / "0001_initial.py")
        for field in re.findall(r"^\s+(\w+) = models\.", m, re.M): self.assertIn(f'"{field}"', mig, field)
        self.assertIn("UniqueConstraint", mig); self.assertIn("unique_user_sign", mig)

    def test_progress_api_is_user_scoped_and_validated(self):
        v = read(APP / "views.py"); self.assertIn("LearnedSign.objects.filter(user=user)", v); self.assertIn("get_or_create(user=request.user", v)
        self.assertIn("sign_id not in SIGN_IDS", v); self.assertIn("status=401", v)

    def test_no_raw_sql_or_unsafe_template_output(self):
        for f in list(ROOT.glob("translator/**/*.py")) + list(TPL.glob("*.html")):
            s = read(f); self.assertNotRegex(s, r"\.raw\(|\.extra\(|cursor\(\)|mark_safe|\|\s*safe\b|autoescape off", str(f))
        for f in JS.glob("*.js"):
            s = read(f); self.assertNotRegex(s, r"\beval\(|document\.write|new Function", f.name)

    def test_innerhtml_only_renders_static_sign_data(self):
        allowed = {"account.js", "dictionary.js", "practice.js", "common.js"}   # these interpolate SIGNS fields / constants only
        for f in JS.glob("*.js"):
            if "innerHTML" in read(f) or "insertAdjacentHTML" in read(f): self.assertIn(f.name, allowed, f.name)
        for f in ("dictionary.js", "practice.js", "account.js"):
            for expr in re.findall(r"\$\{([^}]+)\}", read(JS / f)): self.assertNotRegex(expr, r"location|document\.cookie|\.value|prompt|localStorage|LS\.get", f"{f}: {expr}")

    def test_settings_have_env_driven_production_mode(self):
        s = read(ROOT / "vivalavida" / "settings.py")
        for needle in ("DJANGO_SECRET_KEY", "DJANGO_DEBUG", "DJANGO_ALLOWED_HOSTS", "SECURE_HSTS_SECONDS", "SESSION_COOKIE_SECURE", "CSRF_COOKIE_SECURE", "SECURE_SSL_REDIRECT", "X_FRAME_OPTIONS"):
            self.assertIn(needle, s)
        self.assertIn("CsrfViewMiddleware", s); self.assertIn("translator.middleware.SecurityHeadersMiddleware", s)

    def test_runtime_requirements_are_minimal(self):
        r = read(ROOT / "requirements.txt").lower(); self.assertIn("django", r)
        for heavy in ("numpy", "scikit", "joblib", "scipy"): self.assertNotIn(heavy, r)


class Templates(unittest.TestCase):
    def test_template_tags_balanced_and_static_files_exist(self):
        for f in TPL.glob("*.html"):
            s = read(f); c = {k: len(re.findall(r"{%\s*" + k + r"\b", s)) for k in ("if", "endif", "block", "endblock", "for", "endfor", "with", "endwith")}
            self.assertEqual((c["if"], c["block"], c["for"], c["with"]), (c["endif"], c["endblock"], c["endfor"], c["endwith"]), f.name)
            if "{% static" in s and "{% extends" in s: self.assertIn("{% load static %}", s, f.name)
            for ref in re.findall(r"{%\s*static\s+'([^']+)'", s):
                if not ref.endswith("/"): self.assertTrue((APP / "static" / ref).exists(), f"{f.name}: missing static {ref}")
        self.assertIn("data-signs-url", read(TPL / "base.html"))

    def test_page_scripts_exist_and_each_page_loads_its_module(self):
        for page, js in (("home", "home.js"), ("practice", "practice.js")): self.assertIn(f"translator/js/{js}", read(TPL / f"{page}.html"))
        self.assertIn("letters_lm.json", read(TPL / "base.html")); self.assertNotIn("viva19", read(TPL / "base.html"))

    def test_every_form_post_has_csrf_token(self):
        for f in TPL.glob("*.html"):
            s = read(f)
            for form in re.findall(r"<form[^>]*method=\"post\"[^>]*>(.*?)</form>", s, re.S | re.I): self.assertIn("csrf_token", form, f.name)
        self.assertIn("csrf_token", read(TPL / "auth_base.html"))


class Overlay(unittest.TestCase):
    def test_legend_colours_match_the_overlay_colours(self):
        js = read(JS / "overlay.js"); colours = dict(re.findall(r"(\w+): '(#[0-9A-Fa-f]{6})'", js.split("FINGER_COLORS =")[1].split("};")[0]))
        legend = read(TPL / "_legend.html").upper(); self.assertEqual(len(colours), 6)
        for name, hexv in colours.items(): self.assertIn(hexv.upper(), legend, name)
        self.assertIn("_legend.html", read(TPL / "home.html")); self.assertIn("drawHand", read(JS / "camera.js")); self.assertNotIn("#FF0000", read(JS / "camera.js"))


class Javascript(unittest.TestCase):
    def test_imports_resolve_and_names_are_exported(self):
        exports = {}
        for f in JS.glob("*.js"):
            s = read(f); ex = set(re.findall(r"export\s+(?:async\s+)?(?:const|function|class|let)\s+([\w$]+)", s))
            for m in re.finditer(r"export\s*\{([^}]*)\}", s): ex |= {x.strip().split(" as ")[-1] for x in m.group(1).split(",")}
            exports[f.name] = ex
        for f in JS.glob("*.js"):
            for m in re.finditer(r"import\s*\{([^}]*)\}\s*from\s*'([^']+)'", read(f)):
                src = m.group(2)
                if src.startswith("http"): continue
                name = Path(src).name; self.assertIn(name, exports, f"{f.name}: imports missing file {src}")
                for n in [x.strip().split(" as ")[0] for x in m.group(1).split(",") if x.strip()]: self.assertIn(n, exports[name], f"{f.name}: {n} not exported by {name}")

    def test_camera_configuration_regressions(self):
        s = read(JS / "camera.js")
        self.assertRegex(s, r"numHands:\s*2")                                    # S = two raised hands needs two hands
        self.assertRegex(s, r"for \(const d of \['GPU', 'CPU'\]\)")             # GPU -> CPU fallback, for each of the two recognisers
        self.assertRegex(s, r"\[GestureRecognizer, GR_MODEL, 'recognizeForVideo'\], \[HandLandmarker, MODEL, 'detectForVideo'\]")   # Google GestureRecognizer first, HandLandmarker fallback
        self.assertIn("pagehide", s); self.assertIn("getTracks().forEach", s)
        self.assertRegex(s, r"mediapipe/tasks-vision@\d+\.\d+\.\d+")             # pinned CDN version, not @latest

    def test_user_facing_hold_time_text_matches_engine(self):
        hold = int(re.search(r"HOLD = (\d+)", read(JS / "engine.js")).group(1)) / 1000
        for f in (TPL / "practice.html", TPL / "home.html", JS / "common.js"):
            for secs in re.findall(r"(?:steady for|Hold[^.]{0,40}? for)\s+([\d.]+)\s*(?:s\b|seconds)", read(f)): self.assertEqual(float(secs), hold, f"{f.name}: says {secs}s but HOLD is {hold}s")


class SignsAndModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.signs = json.loads(re.search(r"export const SIGNS = (\[.*?\]);\nexport", read(JS / "signs.js"), re.S).group(1))
        cls.model = json.loads(read(STATIC / "model" / "letters_lm.json"))

    def test_26_signs_a_to_z_with_images_and_phrases(self):
        self.assertEqual([s["id"] for s in self.signs], [chr(97 + i) for i in range(26)])
        for s in self.signs:
            png = STATIC / "img" / "signs" / s["img"]; self.assertTrue(png.exists(), s["id"]); self.assertEqual(png.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")
            for k in ("n", "m", "w", "how", "c"): self.assertTrue(s.get(k), f"{s['id']}.{k}")
        self.assertEqual(len({s["w"] for s in self.signs}), 26, "every letter must have its own phrase")

    def test_python_and_js_sign_tables_agree(self):
        ns = {}; exec(read(APP / "signs.py"), ns); self.assertEqual(list(ns["SIGN_IDS"]), [s["id"] for s in self.signs])
        if "PHRASES" in ns: self.assertEqual([ns["PHRASES"][s["id"]] for s in self.signs], [s["w"] for s in self.signs])

    def test_model_classes_plus_rule_cover_all_26_signs(self):
        labels = [l.lower() for l in self.model["labels"] if l != "NONE"]; self.assertEqual(sorted(labels + ["s"]), [s["id"] for s in self.signs]); self.assertIn("NONE", self.model["labels"])

    def test_model_file_shape(self):
        W, b = self.model["W"], self.model["b"]; self.assertEqual(len(W), len(b)); self.assertEqual(len(W[0]), 267)
        for i in range(1, len(W)): self.assertEqual(len(W[i]), len(W[i - 1][0]))
        self.assertEqual(len(W[-1][0]), len(self.model["labels"]))
        self.assertTrue(all(isinstance(x, float) or isinstance(x, int) for row in W[-1] for x in row))
        g = self.model["gate"]; self.assertTrue(0.5 <= g["min_p"] <= 0.9 and 0.2 <= g["min_margin"] <= 0.6 and 0.3 <= g["max_entropy"] <= 0.6); self.assertEqual(self.model["features"], 267); self.assertEqual(len(self.model["mean"]), 267); self.assertEqual(len(self.model["std"]), 267)

    def test_custom_training_screenshots_present(self):
        for d, n in (("m_thumbs_up", 3), ("p_horns", 3), ("t_love", 3), ("s_two_hands", 2)): self.assertGreaterEqual(len(list((ROOT / "ml" / "data" / "custom" / d).glob("*.jpg"))), n, d)


if __name__ == "__main__":
    unittest.main()

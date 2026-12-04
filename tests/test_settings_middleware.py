"""Settings + middleware logic tested WITHOUT Django (a tiny stub supplies ImproperlyConfigured); full Django behaviour is covered by translator/tests.py."""
import importlib.util, os, sys, types, unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent

class ImproperlyConfigured(Exception): pass

def load_settings(env):
    exc = types.ModuleType("django.core.exceptions"); exc.ImproperlyConfigured = ImproperlyConfigured
    sys.modules.update({"django": types.ModuleType("django"), "django.core": types.ModuleType("django.core"), "django.core.exceptions": exc})
    for k in [k for k in os.environ if k.startswith("DJANGO_")]: del os.environ[k]
    os.environ.update(env)
    spec = importlib.util.spec_from_file_location("settings_under_test", ROOT / "vivalavida" / "settings.py"); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m

class Settings(unittest.TestCase):
    def tearDown(self):
        for k in [k for k in os.environ if k.startswith("DJANGO_")]: del os.environ[k]
    def test_development_defaults_work_with_no_environment(self):
        m = load_settings({}); self.assertTrue(m.DEBUG); self.assertEqual(m.ALLOWED_HOSTS, ["*"]); self.assertFalse(hasattr(m, "SECURE_SSL_REDIRECT"))
    def test_production_requires_secret_key_and_hosts(self):
        with self.assertRaises(ImproperlyConfigured): load_settings({"DJANGO_DEBUG": "0"})
        with self.assertRaises(ImproperlyConfigured): load_settings({"DJANGO_DEBUG": "0", "DJANGO_SECRET_KEY": "k" * 50})
    def test_production_enables_https_only_protections(self):
        m = load_settings({"DJANGO_DEBUG": "0", "DJANGO_SECRET_KEY": "k" * 50, "DJANGO_ALLOWED_HOSTS": "a.com, b.com", "DJANGO_BEHIND_PROXY": "1"})
        self.assertFalse(m.DEBUG); self.assertEqual(m.ALLOWED_HOSTS, ["a.com", "b.com"]); self.assertTrue(m.SECURE_SSL_REDIRECT and m.SESSION_COOKIE_SECURE and m.CSRF_COOKIE_SECURE)
        self.assertGreaterEqual(m.SECURE_HSTS_SECONDS, 31536000); self.assertEqual(m.SECURE_PROXY_SSL_HEADER, ("HTTP_X_FORWARDED_PROTO", "https"))
    def test_secure_defaults_in_every_mode(self):
        m = load_settings({}); self.assertEqual(m.X_FRAME_OPTIONS, "DENY"); self.assertTrue(m.SECURE_CONTENT_TYPE_NOSNIFF and m.SESSION_COOKIE_HTTPONLY)
        self.assertIn("django.middleware.csrf.CsrfViewMiddleware", m.MIDDLEWARE); self.assertNotIn("dev-only-change-me", str(m.CSRF_TRUSTED_ORIGINS))

class Middleware(unittest.TestCase):
    def test_adds_camera_permission_policy_and_report_only_csp(self):
        spec = importlib.util.spec_from_file_location("mw", ROOT / "translator" / "middleware.py"); mw = importlib.util.module_from_spec(spec); spec.loader.exec_module(mw)
        out = mw.SecurityHeadersMiddleware(lambda request: {})(object())
        self.assertIn("camera=(self)", out["Permissions-Policy"]); self.assertIn("microphone=()", out["Permissions-Policy"])
        csp = out["Content-Security-Policy-Report-Only"]; self.assertIn("script-src 'self' https://cdn.jsdelivr.net", csp); self.assertIn("frame-ancestors 'none'", csp)
        self.assertNotIn("Content-Security-Policy", {k for k in out if k == "Content-Security-Policy"})   # report-only: nothing is blocked yet

if __name__ == "__main__":
    unittest.main()

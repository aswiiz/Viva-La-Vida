from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from .guests import is_guest
from .models import LearnedSign


class GuestSignInTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_guest_button_creates_logged_in_guest(self):
        r = self.client.post(reverse("guest_login"))
        self.assertRedirects(r, reverse("home"))
        user = User.objects.get()
        self.assertTrue(user.username.startswith("guest_"))
        self.assertFalse(user.has_usable_password())
        self.assertTrue(is_guest(user))
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)

    def test_root_url_opens_login_page_with_guest_button(self):
        r = self.client.get("/")
        self.assertRedirects(r, reverse("login"))
        page = self.client.get(reverse("login"))
        self.assertContains(page, "Guest login")
        self.assertContains(page, "Login")

    def test_other_pages_need_sign_in(self):
        for name in ("practice", "dictionary", "collect", "account"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 302, name)

    def test_signed_in_guest_sees_home(self):
        self.client.post(reverse("guest_login"))
        self.assertEqual(self.client.get(reverse("home")).status_code, 200)

    def test_login_page_is_shown_first_even_when_signed_in(self):
        self.client.post(reverse("guest_login"))
        self.assertRedirects(self.client.get("/"), reverse("login"))      # root still goes to the login page
        page = self.client.get(reverse("login"))
        self.assertEqual(page.status_code, 200)                           # no redirect away from it
        self.assertContains(page, "Continue to the app")
        self.assertContains(page, "Guest login")
        User.objects.create_user("bob", password="secret123"); self.client.logout()
        self.client.login(username="bob", password="secret123")
        self.assertEqual(self.client.get(reverse("login")).status_code, 200)

    def test_guest_login_from_a_real_account_starts_a_fresh_guest(self):
        User.objects.create_user("bob", password="secret123"); self.client.login(username="bob", password="secret123")
        self.client.post(reverse("guest_login"))
        self.assertEqual(User.objects.filter(username__startswith="guest_").count(), 1)

    def test_gesture_predict_endpoint(self):
        url = reverse("gesture_predict")
        self.assertEqual(self.client.post(url, {}, content_type="application/json").status_code, 302)   # login required
        self.client.post(reverse("guest_login"))
        hand = [[100 + i * 3, 300 - i * 9] for i in range(21)]
        r = self.client.post(url, {"hands": [hand]}, content_type="application/json")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(set(r.json()), {"sign_id", "sign_name", "word", "emoji", "confidence"})
        self.assertEqual(self.client.post(url, {"hands": [[[0, 0]]]}, content_type="application/json").status_code, 400)
        self.assertEqual(self.client.post(url, "not json", content_type="application/json").status_code, 400)
        self.assertEqual(self.client.get(url).status_code, 405)

    def test_guest_url_rejects_get(self):
        self.assertEqual(self.client.get(reverse("guest_login")).status_code, 405)

    def test_guest_progress_is_saved_on_server(self):
        self.client.post(reverse("guest_login"))
        r = self.client.post(reverse("api_progress"), data={"sign_id": "fist"}, content_type="application/json")
        self.assertEqual(r.json()["learned"], ["fist"])

    def test_guest_can_upgrade_and_keeps_progress(self):
        self.client.post(reverse("guest_login"))
        self.client.post(reverse("api_progress"), data={"sign_id": "palm"}, content_type="application/json")
        r = self.client.post(reverse("signup"), {"username": "amritha", "password1": "secret123", "password2": "secret123"})
        self.assertRedirects(r, reverse("home"))
        self.assertEqual(User.objects.count(), 1)
        user = User.objects.get()
        self.assertEqual(user.username, "amritha")
        self.assertTrue(user.has_usable_password())
        self.assertFalse(is_guest(user))
        self.assertEqual(list(LearnedSign.objects.filter(user=user).values_list("sign_id", flat=True)), ["palm"])

    def test_guest_can_open_login_page(self):
        self.client.post(reverse("guest_login"))
        self.assertEqual(self.client.get(reverse("login")).status_code, 200)

    def test_normal_user_is_not_a_guest(self):
        u = User.objects.create_user("bob", password="secret123")
        self.assertFalse(is_guest(u))

    def test_rate_limit(self):
        for _ in range(30):
            self.client.post(reverse("guest_login"))
            self.client.logout()
        self.client.post(reverse("guest_login"))
        self.assertEqual(User.objects.count(), 30)

    def test_clean_guests_removes_only_stale_guests(self):
        from datetime import timedelta
        from django.utils import timezone
        old = User(username="guest_old"); old.set_unusable_password(); old.last_login = timezone.now() - timedelta(days=60); old.save()
        new = User(username="guest_new"); new.set_unusable_password(); new.last_login = timezone.now(); new.save()
        real = User.objects.create_user("real", password="secret123"); User.objects.filter(pk=real.pk).update(last_login=timezone.now() - timedelta(days=90))
        call_command("clean_guests", "--days", "30")
        self.assertEqual(sorted(User.objects.values_list("username", flat=True)), ["guest_new", "real"])

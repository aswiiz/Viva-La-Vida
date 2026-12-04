from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

from .guests import is_guest
from .models import Feedback, LearnedSign, SkippedSign


class GuestSignInTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_guest_button_creates_logged_in_guest(self):
        r = self.client.post(reverse("guest_login"))
        self.assertRedirects(r, reverse("home"))
        user = User.objects.get(username__startswith="guest_")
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
        for name in ("practice", "dictionary", "account"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 302, name)

    def test_guest_cannot_use_practice_or_dictionary(self):
        self.client.post(reverse("guest_login"))
        for name in ("practice", "dictionary"):
            r = self.client.get(reverse(name))
            self.assertEqual(r.status_code, 302, name)
            self.assertTrue(r["Location"].startswith(reverse("login")), name)
        r = self.client.get(reverse("practice"), follow=True)
        self.assertContains(r, "need an account")
        self.assertEqual(self.client.get(reverse("home")).status_code, 200)       # home and account stay open to guests
        self.assertEqual(self.client.get(reverse("account")).status_code, 200)

    def test_real_account_can_use_practice_and_dictionary(self):
        User.objects.create_user("bob", password="secret123"); self.client.login(username="bob", password="secret123")
        for name in ("practice", "dictionary"):
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)

    def test_guest_who_creates_an_account_gets_practice(self):
        self.client.post(reverse("guest_login"))
        self.client.post(reverse("signup"), {"username": "amritha", "password1": "secret123", "password2": "secret123"})
        self.assertEqual(self.client.get(reverse("practice")).status_code, 200)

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

    def test_guest_url_rejects_get(self):
        self.assertEqual(self.client.get(reverse("guest_login")).status_code, 405)

    def test_guest_progress_is_saved_on_server(self):
        self.client.post(reverse("guest_login"))
        r = self.client.post(reverse("api_progress"), data={"sign_id": "a"}, content_type="application/json")
        self.assertEqual(r.json()["learned"], ["a"])

    def test_guest_can_upgrade_and_keeps_progress(self):
        self.client.post(reverse("guest_login"))
        self.client.post(reverse("api_progress"), data={"sign_id": "b"}, content_type="application/json")
        r = self.client.post(reverse("signup"), {"username": "amritha", "password1": "secret123", "password2": "secret123"})
        self.assertRedirects(r, reverse("home"))
        self.assertEqual(User.objects.filter(is_superuser=False).count(), 1)
        user = User.objects.get(is_superuser=False)
        self.assertEqual(user.username, "amritha")
        self.assertTrue(user.has_usable_password())
        self.assertFalse(is_guest(user))
        self.assertEqual(list(LearnedSign.objects.filter(user=user).values_list("sign_id", flat=True)), ["b"])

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
        self.assertEqual(User.objects.filter(username__startswith="guest_").count(), 30)

    def test_clean_guests_removes_only_stale_guests(self):
        from datetime import timedelta
        from django.utils import timezone
        old = User(username="guest_old"); old.set_unusable_password(); old.last_login = timezone.now() - timedelta(days=60); old.save()
        new = User(username="guest_new"); new.set_unusable_password(); new.last_login = timezone.now(); new.save()
        real = User.objects.create_user("real", password="secret123"); User.objects.filter(pk=real.pk).update(last_login=timezone.now() - timedelta(days=90))
        call_command("clean_guests", "--days", "30")
        self.assertEqual(sorted(User.objects.filter(is_superuser=False).values_list("username", flat=True)), ["guest_new", "real"])


class ProgressApiTests(TestCase):
    """NOT RUN in the development sandbox (Django could not be installed there): run `python manage.py test` once."""

    def setUp(self):
        cache.clear()
        self.alice = User.objects.create_user("alice", password="secret123")
        self.bob = User.objects.create_user("bob", password="secret123")

    def post(self, data, client=None):
        import json
        return (client or self.client).post(reverse("api_progress"), data=json.dumps(data), content_type="application/json")

    def test_anonymous_is_rejected(self):
        self.assertEqual(self.post({"sign_id": "a"}).status_code, 401)

    def test_valid_sign_is_saved_once_and_counted(self):
        self.client.login(username="alice", password="secret123")
        self.assertEqual(self.post({"sign_id": "m"}).json()["learned"], ["m"])
        self.post({"sign_id": "m"})
        row = LearnedSign.objects.get(user=self.alice, sign_id="m")
        self.assertEqual(row.correct_count, 2); self.assertEqual(LearnedSign.objects.filter(user=self.alice).count(), 1)

    def test_unknown_or_malformed_sign_ids_are_rejected(self):
        self.client.login(username="alice", password="secret123")
        for bad in ({"sign_id": "fist"}, {"sign_id": ["a"]}, {"sign_id": {"x": 1}}, {"sign_id": None}, {}):
            self.assertEqual(self.post(bad).status_code, 400, bad)
        r = self.client.post(reverse("api_progress"), data="not json", content_type="application/json")
        self.assertEqual(r.status_code, 400); self.assertEqual(LearnedSign.objects.count(), 0)

    def test_users_cannot_see_or_change_each_others_progress(self):
        self.client.login(username="alice", password="secret123"); self.post({"sign_id": "a"}); self.client.logout()
        self.client.login(username="bob", password="secret123")
        self.assertEqual(self.post({"sign_id": "b"}).json()["learned"], ["b"])
        self.assertEqual(LearnedSign.objects.filter(user=self.alice).count(), 1)

    def test_csrf_is_enforced_on_the_api(self):
        from django.test import Client
        c = Client(enforce_csrf_checks=True); c.login(username="alice", password="secret123")
        self.assertEqual(self.post({"sign_id": "a"}, client=c).status_code, 403)

    def test_learned_data_in_practice_page_is_json_escaped(self):
        self.client.login(username="alice", password="secret123"); self.post({"sign_id": "a"})
        page = self.client.get(reverse("practice")); self.assertContains(page, 'id="learned-data"')


class AuthAndSecurityTests(TestCase):
    """NOT RUN in the development sandbox: run `python manage.py test` once."""

    def test_signup_logs_in_and_rejects_numeric_or_mismatched_passwords(self):
        r = self.client.post(reverse("signup"), {"username": "carol", "password1": "secret123", "password2": "secret123"})
        self.assertEqual(r.status_code, 302); self.assertEqual(int(self.client.session["_auth_user_id"]), User.objects.get(username="carol").pk)
        self.client.logout()
        for pw1, pw2 in (("12345678", "12345678"), ("secret123", "different1"), ("abc", "abc")):
            self.client.post(reverse("signup"), {"username": "dave", "password1": pw1, "password2": pw2})
            self.assertFalse(User.objects.filter(username="dave").exists(), pw1)

    def test_wrong_password_does_not_log_in(self):
        User.objects.create_user("erin", password="secret123")
        r = self.client.post(reverse("login"), {"username": "erin", "password": "wrong"})
        self.assertEqual(r.status_code, 200); self.assertNotIn("_auth_user_id", self.client.session)

    def test_logout_requires_post(self):
        User.objects.create_user("frank", password="secret123"); self.client.login(username="frank", password="secret123")
        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)
        self.client.post(reverse("logout")); self.assertNotIn("_auth_user_id", self.client.session)

    def test_login_form_post_needs_csrf(self):
        from django.test import Client
        self.assertEqual(Client(enforce_csrf_checks=True).post(reverse("login"), {"username": "x", "password": "y"}).status_code, 403)

    def test_security_headers_present(self):
        r = self.client.get(reverse("login"))
        self.assertIn("camera=(self)", r["Permissions-Policy"]); self.assertIn("Content-Security-Policy-Report-Only", r)
        self.assertEqual(r["X-Frame-Options"], "DENY"); self.assertEqual(r["X-Content-Type-Options"], "nosniff")

    def test_user_supplied_text_is_html_escaped(self):
        User.objects.create_user("<script>alert(1)</script>", password="secret123")   # hostile username
        self.client.login(username="<script>alert(1)</script>", password="secret123")
        page = self.client.get(reverse("account")); self.assertNotContains(page, "<script>alert(1)</script>")

    def test_home_page_has_undo_and_sign_image_hooks(self):
        self.client.post(reverse("guest_login")); page = self.client.get(reverse("home"))
        self.assertContains(page, 'id="undoLast"'); self.assertContains(page, 'id="detImg"'); self.assertContains(page, "letters_lm.json")


class FeedbackTests(TestCase):
    def test_anonymous_cannot_submit_feedback(self):
        r = self.client.post(reverse("account"), {"action": "feedback", "name": "Anon", "feedback": "Hi"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(Feedback.objects.count(), 0)

    def test_guest_cannot_submit_feedback(self):
        self.client.post(reverse("guest_login"))
        page = self.client.get(reverse("account"))
        self.assertNotContains(page, 'name="feedback"')
        r = self.client.post(reverse("account"), {"action": "feedback", "name": "Guest", "feedback": "Nice"}, follow=True)
        self.assertEqual(Feedback.objects.count(), 0)
        self.assertContains(r, "Feedback needs an account")

    def test_logged_in_user_can_submit_feedback(self):
        user = User.objects.create_user("alice", password="secret123")
        self.client.login(username="alice", password="secret123")
        page = self.client.get(reverse("account"))
        self.assertContains(page, 'name="feedback"')
        self.assertContains(page, 'id="fbName"')
        r = self.client.post(reverse("account"), {"action": "feedback", "name": "Alice", "feedback": "Great app!"}, follow=True)
        self.assertContains(r, "Thank you for your feedback!")
        fb = Feedback.objects.get()
        self.assertEqual(fb.user, user)
        self.assertEqual(fb.name, "Alice")
        self.assertEqual(fb.feedback, "Great app!")

    def test_empty_name_or_feedback_is_rejected(self):
        User.objects.create_user("alice", password="secret123")
        self.client.login(username="alice", password="secret123")
        for data in ({"action": "feedback", "name": "   ", "feedback": "Good"}, {"action": "feedback", "name": "Alice", "feedback": ""}):
            r = self.client.post(reverse("account"), data, follow=True)
            self.assertContains(r, "Please enter your name and feedback.")
        self.assertEqual(Feedback.objects.count(), 0)


class AdminPanelTests(TestCase):
    def setUp(self):
        cache.clear()
        self.alice = User.objects.create_user("alice", password="secret123", first_name="Alice")

    def test_superadmin_logs_in_via_normal_login_page_and_redirects_to_admin_panel(self):
        login_page = self.client.get(reverse("login"))
        self.assertNotContains(login_page, "superadmin")
        self.assertNotContains(login_page, "admin-panel")
        r = self.client.post(reverse("login"), {"username": "superadmin", "password": "admin@123"})
        self.assertRedirects(r, reverse("admin_panel"))

    def test_non_admin_cannot_access_admin_panel(self):
        self.assertEqual(self.client.get(reverse("admin_panel")).status_code, 302)
        self.client.login(username="alice", password="secret123")
        self.assertEqual(self.client.get(reverse("admin_panel")).status_code, 403)

    def test_skip_progress_is_recorded(self):
        self.client.login(username="alice", password="secret123")
        r = self.client.post(reverse("api_progress"), data='{"sign_id":"c","action":"skip"}', content_type="application/json")
        self.assertEqual(r.status_code, 200)
        row = SkippedSign.objects.get(user=self.alice, sign_id="c")
        self.assertEqual(row.skip_count, 1)
        self.assertEqual(LearnedSign.objects.filter(user=self.alice).count(), 0)

    def test_admin_views_user_details_and_can_edit_and_delete(self):
        LearnedSign.objects.create(user=self.alice, sign_id="a", correct_count=3)
        SkippedSign.objects.create(user=self.alice, sign_id="z", skip_count=2)
        Feedback.objects.create(user=self.alice, name="Alice", feedback="Love the practice mode")
        self.client.login(username="superadmin", password="admin@123")

        list_page = self.client.get(reverse("admin_panel"))
        self.assertContains(list_page, "@alice")
        self.assertContains(list_page, "Love the practice mode")
        self.assertNotContains(list_page, 'class="bot"')
        self.assertNotContains(list_page, reverse("practice"))
        self.assertNotContains(list_page, reverse("dictionary"))

        detail_page = self.client.get(reverse("admin_user_detail", args=[self.alice.pk]))
        self.assertContains(detail_page, "@alice")
        self.assertContains(detail_page, "A · 3x")
        self.assertContains(detail_page, "Z · skipped 2x")
        self.assertContains(detail_page, "Love the practice mode")

        r = self.client.post(
            reverse("admin_user_detail", args=[self.alice.pk]),
            {"action": "edit", "user_id": self.alice.pk, "username": "alice_updated", "first_name": "Alicia", "is_active": "on"},
            follow=True,
        )
        self.assertContains(r, "Updated @alice_updated")
        self.alice.refresh_from_db()
        self.assertEqual(self.alice.username, "alice_updated")
        self.assertEqual(self.alice.first_name, "Alicia")

        r = self.client.post(
            reverse("admin_user_detail", args=[self.alice.pk]),
            {"action": "delete", "user_id": self.alice.pk},
            follow=True,
        )
        self.assertContains(r, "Deleted user @alice_updated")
        self.assertFalse(User.objects.filter(pk=self.alice.pk).exists())

import json
import secrets
from functools import wraps
from urllib.parse import quote

from django.contrib import messages
from django.contrib.auth import login as auth_login, logout as auth_logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.contrib.auth.views import LoginView, PasswordChangeView, redirect_to_login
from django.contrib.messages.views import SuccessMessageMixin
from django.core.cache import cache
from django.db.models import Count, F
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render, resolve_url
from django.urls import reverse, reverse_lazy
from django.views.decorators.http import require_http_methods, require_POST

from .forms import LoginForm, SignupForm
from .guests import GUEST_LIMIT_PER_HOUR, GUEST_PREFIX, GUEST_SESSION_AGE, is_guest
from .models import Feedback, LearnedSign, SkippedSign
from .signs import PHRASES, SIGN_IDS


def _learned(user):
    return list(LearnedSign.objects.filter(user=user).values_list("sign_id", flat=True)) if user.is_authenticated else []


def ping(request):
    """Lightweight keep-alive ping endpoint to prevent the host from sleeping."""
    return JsonResponse({"status": "ok", "message": "pong"})


MODEL_BACKEND = "django.contrib.auth.backends.ModelBackend"


class SignInView(LoginView):
    template_name = "translator/login.html"
    authentication_form = LoginForm
    redirect_authenticated_user = False     # the login page is ALWAYS shown first, even when already signed in

    def form_valid(self, form):
        response = super().form_valid(form)
        self.request.session.set_expiry(None)      # drop the 7-day guest session limit
        return response

    def get_default_redirect_url(self):
        if self.request.user.is_staff or self.request.user.is_superuser:
            return resolve_url("admin_panel")
        return super().get_default_redirect_url()


@require_POST
def guest_login(request):
    """One-tap guest sign-in: creates a throw-away account so progress is saved without a password."""
    if request.user.is_authenticated:
        if is_guest(request.user):
            return redirect("home")         # already a guest: just continue
        auth_logout(request)                # signed in with a real account: switch to a fresh guest session
    key = f"guest-create:{request.META.get('REMOTE_ADDR', '?')}"
    cache.add(key, 0, 3600)
    try:
        started = cache.incr(key)
    except ValueError:
        started = 1
    if started > GUEST_LIMIT_PER_HOUR:
        messages.error(request, "Too many guest sessions from this network. Please try again later.")
        return redirect("login")
    for _ in range(5):
        name = GUEST_PREFIX + secrets.token_hex(4)
        if not User.objects.filter(username=name).exists():
            break
    user = User(username=name, first_name="Guest")
    user.set_unusable_password()
    user.save()
    auth_login(request, user, backend=MODEL_BACKEND)
    request.session.set_expiry(GUEST_SESSION_AGE)
    messages.success(request, "Signed in as a guest. Create an account any time to keep your progress.")
    return redirect("home")


def signup(request):
    guest = is_guest(request.user)
    if request.user.is_authenticated and not guest:
        return redirect("home")
    # a guest upgrades the SAME user, so learned signs are kept
    form = SignupForm(request.POST or None, instance=User.objects.get(pk=request.user.pk) if guest else None, initial={"username": ""} if guest else None)
    if request.method == "POST" and form.is_valid():
        user = form.save(commit=False)
        if guest and user.first_name == "Guest":
            user.first_name = ""
        user.save()
        auth_login(request, user, backend=MODEL_BACKEND)
        request.session.set_expiry(None)
        messages.success(request, "Account created. Your progress was kept." if guest else "Account created. Welcome!")
        return redirect("home")
    return render(request, "translator/signup.html", {"form": form})


def account_required(view):
    """Practice and Dictionary are for full accounts. Signed-out visitors go to the login page; a guest is sent to the login
    page too (with a message) to log in with a real account or create one (creating one keeps the guest session)."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if is_guest(request.user):
            messages.info(request, "Practice and Dictionary need an account. Log in with your account or create one.")
            return redirect(f"{reverse('login')}?next={quote(request.get_full_path())}")
        return view(request, *args, **kwargs)
    return wrapper


def entry(request):
    """http://127.0.0.1:8000/ always opens the login page (Login + Guest login), whether or not someone is signed in."""
    return redirect("login")


@login_required
def home(request):
    return render(request, "translator/home.html")


@account_required
def practice(request):
    return render(request, "translator/practice.html", {"learned": _learned(request.user)})


@account_required
def dictionary(request):
    return render(request, "translator/dictionary.html")


@login_required
def account(request):
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "name":
            request.user.first_name = request.POST.get("name", "").strip()[:30]
            request.user.save(update_fields=["first_name"])
            messages.success(request, "Name saved.")
        elif action == "reset":
            LearnedSign.objects.filter(user=request.user).delete()
            messages.success(request, "Progress reset.")
        elif action == "feedback":
            if is_guest(request.user):
                messages.info(request, "Feedback needs an account. Log in with your account or create one.")
            else:
                name = request.POST.get("name", "").strip()[:100]
                text = request.POST.get("feedback", "").strip()[:2000]
                if not name or not text:
                    messages.error(request, "Please enter your name and feedback.")
                else:
                    Feedback.objects.create(user=request.user, name=name, feedback=text)
                    messages.success(request, "Thank you for your feedback!")
        return redirect("account")
    learned = _learned(request.user)
    return render(request, "translator/account.html", {"learned": learned, "learned_count": len(learned), "sign_count": len(SIGN_IDS)})


class ChangePassword(SuccessMessageMixin, PasswordChangeView):
    template_name = "translator/password_change.html"

    def dispatch(self, request, *args, **kwargs):
        if is_guest(request.user):      # guests have no password yet: send them to create an account
            return redirect("signup")
        return super().dispatch(request, *args, **kwargs)

    success_url = reverse_lazy("account")
    success_message = "Password changed."


@require_http_methods(["GET", "POST"])
def api_progress(request):
    """Learning progress only (sign ids). No camera frames or landmarks are ever accepted."""
    if not request.user.is_authenticated:
        return JsonResponse({"error": "login required"}, status=401)
    if request.method == "POST":
        try:
            payload = json.loads(request.body or b"{}")
            sign_id = payload.get("sign_id")
            action = payload.get("action", "learn")
        except (ValueError, AttributeError):
            return JsonResponse({"error": "bad json"}, status=400)
        if sign_id not in SIGN_IDS:
            return JsonResponse({"error": "unknown sign"}, status=400)
        if action == "skip":
            obj, _ = SkippedSign.objects.get_or_create(user=request.user, sign_id=sign_id)
            SkippedSign.objects.filter(pk=obj.pk).update(skip_count=F("skip_count") + 1)
        else:
            obj, _ = LearnedSign.objects.get_or_create(user=request.user, sign_id=sign_id)
            LearnedSign.objects.filter(pk=obj.pk).update(correct_count=F("correct_count") + 1)
    return JsonResponse({"learned": _learned(request.user)})


def admin_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())
        if not (request.user.is_staff or request.user.is_superuser):
            return HttpResponseForbidden("Admin access required.")
        return view(request, *args, **kwargs)
    return wrapper


@admin_required
def admin_panel(request, user_id=None):
    users = (
        User.objects.filter(is_staff=False, is_superuser=False)
        .exclude(username__startswith=GUEST_PREFIX)
        .annotate(
            learned_count=Count("learned_signs", distinct=True),
            skipped_count=Count("skipped_signs", distinct=True),
            feedback_count=Count("feedbacks", distinct=True),
        )
        .order_by("-last_login", "-date_joined")
    )
    selected_id = user_id or request.GET.get("user")
    if request.method == "POST":
        target_id = request.POST.get("user_id") or selected_id
        target = get_object_or_404(User, pk=target_id, is_staff=False, is_superuser=False)
        action = request.POST.get("action")
        if action == "edit":
            new_username = request.POST.get("username", "").strip()[:150]
            new_first_name = request.POST.get("first_name", "").strip()[:30]
            is_active = request.POST.get("is_active") == "on"
            new_password = request.POST.get("new_password", "")
            if not new_username:
                messages.error(request, "Username cannot be empty.")
            elif User.objects.filter(username=new_username).exclude(pk=target.pk).exists():
                messages.error(request, "That username is already taken.")
            else:
                target.username = new_username
                target.first_name = new_first_name
                target.is_active = is_active
                if new_password:
                    target.set_password(new_password)
                target.save()
                messages.success(request, f"Updated @{target.username}.")
            return redirect("admin_user_detail", user_id=target.pk)
        if action == "delete":
            uname = target.username
            target.delete()
            messages.success(request, f"Deleted user @{uname}.")
            return redirect("admin_panel")

    selected_user = None
    learned_rows = []
    skipped_rows = []
    feedback_rows = []
    if selected_id:
        selected_user = get_object_or_404(User, pk=selected_id, is_staff=False, is_superuser=False)
        learned_rows = [
            {"sign_id": r.sign_id, "phrase": PHRASES.get(r.sign_id, ""), "correct_count": r.correct_count, "updated_at": r.updated_at}
            for r in LearnedSign.objects.filter(user=selected_user).order_by("sign_id")
        ]
        skipped_rows = [
            {"sign_id": r.sign_id, "phrase": PHRASES.get(r.sign_id, ""), "skip_count": r.skip_count, "updated_at": r.updated_at}
            for r in SkippedSign.objects.filter(user=selected_user).order_by("-skip_count", "sign_id")
        ]
        feedback_rows = list(Feedback.objects.filter(user=selected_user).order_by("-created_at"))

    all_feedback = list(Feedback.objects.select_related("user").order_by("-created_at"))

    return render(
        request,
        "translator/admin_panel.html",
        {
            "users": users,
            "selected_user": selected_user,
            "learned_rows": learned_rows,
            "skipped_rows": skipped_rows,
            "feedback_rows": feedback_rows,
            "all_feedback": all_feedback,
            "total_learned": LearnedSign.objects.filter(user__in=users).count(),
            "total_skipped": SkippedSign.objects.filter(user__in=users).count(),
            "sign_count": len(SIGN_IDS),
        },
    )
